#!/usr/bin/env python3
"""superh — super-harness 并行调度 CLI（/super-harness:run 用）。

单条 story 的流水线写在 .claude/harness/pipeline.md：B0-B3 由 worker 在独立
worktree 里按 lane 模式执行，B4 及之后（build-sync / retro）由主 worktree
的调度者串行执行。本脚本负责调度层所有确定性的部分：就绪判定、worktree 准备、
worker 进程启动、合流（rebase + 账本冲突自动消解 + tag 搬迁 + 合流验证 + ff 合并）、看板。

状态存放在 `$(git rev-parse --git-common-dir)/super-harness/`，不进 git，所有
worktree 看到的是同一份。每个文件只有一个写入者：

    lanes/<KEY>.json         调度者（主 agent 经本脚本）写：phase / onto / notes /
                             op（正在运行的 prepare / integrate：pid + 启动时间 + 子进程组）
    lanes/<KEY>.proc.json    launch 进程写：pid / child_pid（各带启动时间）/ session_id / exit_code
    lanes/<KEY>.result.json  worker 写（经 `superh.py report`）：status / summary
    lanes/<KEY>.watch.json   watch 进程写：pid
    lanes/<KEY>.reopen.json  worker 写（经 `reopen`）：本 story 自己重开 spec 的次数
    lanes/<KEY>.notes.json   reopen / resume / override 写：还没有 spec 时的答复，下一次 worker prompt 带上
    flaky.json               按负载抖动处理过的测试用例（worker 经 `flaky` 写，flock 串行）
    decisions.json           决策收件箱（worker 的 reopen、调度者的 decide / resume、launch /
                             integrate 导入的漏后缀记录和 spec 待确认项、用户的 confirm /
                             override 都会写，经 flock 串行）
    resources.json           已执行 resource_acquire、还没 release 的资源（经 flock）
    post_epic.json           post_epic_command 推迟中 / 已执行的 epic
    epic_verify.json         epic-verify 进行中的标记和各 epic 的结果；结果全文在 epic-verify/epic-<N>.md
    dispatcher.lock          start-run 写：持有调度权的会话（pid + 启动时间）

子命令（都在项目根目录或任一 worktree 内运行）：

    env                     打印路径与生效配置（JSON）
    doctor                  只读检查：copy_paths / link_paths 补进 lane 后 lane 是否干净
    plan [--json]           列出每条未完成 story 的就绪情况与等待原因
    tick                    调度者每轮循环读的结构化快照（JSON），含 next_action
    board [--json] [--full] 看板：先列需要人处理的 lane；--full 待确认项不截断
    start-run [--epic N-M]  取调度锁，固定本次运行的 sprint 分支（--epic：只派发这些 epic 的 story）
    end-run [--finished]    释放调度锁（--finished：再执行 env_down_command）
    prepare <KEY>           开 worktree + 分支，补齐未入库的基建文件，跑 prepare_command
    launch <KEY>            前台运行 worker（headless claude -p），退出时落盘；
                            调度者用 Bash run_in_background 调它
    watch <KEY>             launch 进程没了但 claude 还在跑时，阻塞到 claude 退出（后台运行）
    report <KEY> --status S worker 回报结果（ready / blocked / failed / quota）；
                            --verify incomplete --note N：B1 的验证没跑完
    integrate <KEY>         rebase 到 sprint 分支 → 账本冲突自动消解 → 搬 tag →
                            比对 rebase 改了内容的提交 → integrate_hook_command →
                            worktree 内 build-verify → verify_command（rebase 过、worker 说验证
                            没跑完或 verify_when=always 时跑）→ ff 合并进主 worktree
    postmerge <KEY>         只读：已合入的 lane 收口还差哪一步（NEXT=sync / tag / finish）
    mark <KEY> --phase P    调度者推进 phase（done / held）
    retry <KEY>             worker 失败后重新排队（保留 worktree，续作）；--disk-full / --rate-limited 批量
    resume <KEY> --note N   把用户的决定写进 spec、提交、挪 followup-start，重新排队
    reopen <KEY> --why W    worker 用：intent gap 按推荐项代答（--decisions-file）或瞬态失败后重开 spec
    decide <KEY|-> ...      调度者记一条自己按推荐项做的决定
    decisions [--all]       列出决策收件箱
    confirm <ID...>|--all   确认决定
    override <ID> --answer  推翻一条决定：没合入的 lane 回退到决定之前，按新答复重跑
    spec-decisions <KEY>    把 spec `### 待用户确认` 段（及旧写法）的条目导入收件箱
    post-epic <N>           epic retro 之后执行 post_epic_command（有 lane 在跑时推迟）
    epic-verify <N>         epic 最后一路收口之后、retro 之前跑 epic_verify_command，结果写给 retro
    cleanup <KEY>           done 之后删 worktree 与分支（先跑 lane_cleanup_command）
    abandon <KEY> --yes     放弃本路：删 worktree / 分支 / 未 done 的 harness tag
    disk / disk-cleanup     磁盘余量；余量不足、没有 lane 在跑时执行一次 disk_cleanup_command
    mem [--json]            可用内存和 mem_min_available_gb
    mem-wait                阻塞到内存回到阈值以上、可以重排下一路被回收的 lane（后台运行）
    rate-wait               阻塞到某一路因 API 限流停下的 lane 可以续跑（后台运行）
    regate <KEY>            retro_gate 兑现之后：lane rebase 到 sprint 分支，恢复没提交的改动，挪 start tag
                            和 spec 的 baseline_revision，被 gate 拦下的这一路重新排队
    build-slot -- <命令>    拿一个编译令牌（build_slots）再运行命令，退出码是命令的
    keep-patch <KEY>        bad_spec 回环回退代码之前，把工作树改动存到 lanes/<KEY>.keep-<n>.patch
    flaky [KEY] --test T    记下按负载抖动处理的测试用例（用例名、输出摘录、load average、
                            本流水线同时在跑的命令）；--list 列出，--known T 登记为已知抖动
    submodule-branches      列出（--prune 删除）子模块里已经并入主线的 lane 分支；
                            remote 上的也列出，--prune --remote 才删
    submodule-update        主 worktree 的子模块检出和指针对不上时重新 update（postmerge 的 NEXT）
    submodule-advance       run-inline 的 B4 之后：子模块主线快进到父仓库指针，按 push 配置推送

退出码：0 成功；1 halt / 参数错误；3 integrate 遇到需要处理的代码冲突；
4 STATUS=busy（这一路的 prepare / integrate 还在运行）或 STATUS=locked（另一个
会话持有调度锁）；5 STATUS=disk-low / disk-full / mem-low；128+N 被信号 N 中断。

prepare / integrate 可能要跑很久（prepare_command、verify_command），调度者用
Bash 的后台模式运行它们。被外部杀掉也不会死循环：运行中的标记留在 lane 上，
下一次运行发现标记的进程已不在，就先结束它留下的子进程组，再续跑；连续被打断
超过 MAX_INTERRUPTS 次就把这一路挂起（held）。
"""

from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import argparse  # noqa: E402
import datetime  # noqa: E402
import fnmatch  # noqa: E402
import glob  # noqa: E402
import hashlib  # noqa: E402
import json  # noqa: E402
import os  # noqa: E402
import re  # noqa: E402
import shlex  # noqa: E402
import shutil  # noqa: E402
import signal  # noqa: E402
import subprocess  # noqa: E402
import tempfile  # noqa: E402
import traceback  # noqa: E402
import time  # noqa: E402
from contextlib import contextmanager  # noqa: E402
from pathlib import Path  # noqa: E402

try:  # noqa: E402
    import fcntl
except ImportError:  # not on POSIX: the guard degrades to the O_EXCL-free check
    fcntl = None

TERMINAL_FALLBACK = ("done", "wont-do", "cancelled", "canceled")
CARRY_TAGS = ("built", "followup-start", "followup")
LEDGER_TAKE_OURS_RE = re.compile(r"^(sprint-status\.yaml|harness-ledger\.yaml|epic-\d+-context\.md)$")
LEDGER_UNION = ("deferred-work.md",)
PERSON_STAGES = ("conflict", "held", "blocked", "failed", "quota", "crashed", "disk_full", "reclaimed",
                 "rate_limited")
# An integrate / prepare that was killed from outside (the session's Bash call hit
# its time limit, the session ended) is resumed this many times; one more kill
# holds the lane instead of looping tick → integrate → kill forever.
MAX_INTERRUPTS = 2
# integrate failures that are not caused by the lane (the sprint branch moved under
# it) are retried this many times in a row before the lane is held.
MAX_TRANSIENT = 3
EXIT_BUSY = 4   # STATUS=busy (this lane's prepare/integrate is already running) or STATUS=locked
EXIT_DISK = 5   # STATUS=disk-low (free space under disk_min_free_gb) or STATUS=disk-full (verify hit ENOSPC)
# hold_kind values integrate sets; a lane held with one of these is accepted by a
# manual `integrate` re-run once the person has fixed the cause.
INTEGRATE_HOLD_KINDS = ("verify", "verify-env", "build-verify", "lane-dirty", "rebase", "branch-missing",
                        "worktree-missing", "interrupted", "ff", "retry-limit", "git-error", "error",
                        "ledger", "disk", "sequence", "submodule", "rebase_check", "hook")
# Lane stages a person (or `resume`) has to act on before the lane moves again.
# With blocked_policy=continue they stop holding back the serial order and the
# epic / retro barriers; explicit depends_on still waits for them.
STUCK_STAGES = ("blocked", "failed", "held", "conflict")
# How many times a worker may reopen its own spec (pipeline.md §3.3) per story.
REOPEN_LIMITS = {"decision": 2, "transient": 1}
SPEC_STATUSES = ("draft", "ready-for-dev", "in-progress", "in-review")
# issue #61: hold_kinds a worker can repair in its own lane (`resume --note`), and how
# many times per lane before it is the person's.
REPAIR_KINDS = ("verify", "build-verify")
MAX_REPAIRS = 2
LOCK_FILE = "dispatcher.lock"
# issue #31: what a full disk prints. cargo: "No space left on device (os error 28)";
# Python: "[Errno 28] No space left on device"; node / libuv: "ENOSPC".
ENOSPC_RE = re.compile(r"No space left on device|os error 28\b|\bENOSPC\b|\[Errno 28\]")
# A lane that failed on a full disk is retried automatically this many times once
# space is back; a story whose own tests print ENOSPC can't loop forever.
MAX_DISK_RETRIES = 2
DISK_FILE = "disk.json"
# A spec shorter than this share of its backup (and the backup at least
# SPEC_SHRINK_MIN bytes) is treated as truncated, like a 0-byte one.
SPEC_SHRINK_RATIO = 0.5
SPEC_SHRINK_MIN = 1024

DEFAULT_CONFIG = {
    "max_slots": 2,
    "no_deps_policy": "serial",          # serial | epic-parallel
    "epic_barrier": True,                # false = 只按依赖调度，允许跨 epic 并行
    "retro_barrier": True,
    "worktree_root": "",                 # 空 = <repo 上级目录>/<repo 名>.worktrees
    "branch_prefix": "story/",
    "copy_paths": [".claude/harness", ".claude/skills", ".agents/skills", "_bmad",
                   ".claude/settings.local.json"],
    "link_paths": [],
    "prepare_command": "",
    "prepare_timeout_sec": 600,
    "verify_command": "",
    "verify_timeout_sec": 1800,
    "verify_timeout_retries": 1,         # verify_command 超时后自动重跑的次数（失败不重跑）
    "env_check_command": "",             # 前置环境是否就绪（exit 0 = 就绪）
    "env_up_command": "",                # 环境没就绪时执行一次，起好后再检查
    "env_down_command": "",              # end-run --finished 时执行
    "env_timeout_sec": 600,
    "decision_mode": "proceed",          # proceed = 有推荐项就按推荐项续跑、记进收件箱；ask = 停下等人
    "blocked_policy": "wait",            # wait | continue（受阻的 lane 不再挡串行顺序、epic 屏障、retro 屏障）
    "worker_permission_mode": "bypassPermissions",
    "worker_model": "",
    "claude_bin": "claude",
    "keep_worktrees": False,
    "deps_overrides": {},
    "resources": {},                     # story key / glob → [资源名]：同一资源同一时间只给一路（issue #22）
    "resource_acquire": {},              # 资源名 → 第一条要用它的 story 启动前执行的命令
    "resource_release": {},              # 资源名 → 最后一条要用它的 story 完成后执行的命令
    "lane_cleanup_command": "",          # cleanup / abandon 删 worktree 之前执行（issue #26）
    "post_epic_command": "",             # epic retro 之后、没有 lane 在跑时执行（post-epic）
    "hook_timeout_sec": 1800,            # 上面两个钩子和 resource_* 命令的超时
    # issue #31：磁盘余量。低于 disk_min_free_gb 时不派发新 lane、暂缓合流；0 = 不检查
    "disk_check_paths": [],              # 空 = worktree_root 和主 worktree 所在的分区
    "disk_min_free_gb": "auto",          # auto = 10G，但不超过该分区容量的 10%；0 = 不检查
    "disk_cleanup_command": "",          # 余量不足、没有 lane 在跑时执行一次（disk-cleanup）
    # issue #34：内存。可用内存低于 mem_min_available_gb 时不派发新 lane；0 = 不检查
    "mem_min_available_gb": "auto",      # auto = MemTotal 的 10%，最多 4G
    "build_slots": 0,                    # build-slot 同一时间最多给几路；0 = 不限（build-slot 直接运行命令）
    "story_env_names": [],               # story 起的一次性容器 / compose 项目的名字，如 'duo-e2e-{epic}{seq}*'（issue #57）
    "build_slot_wait_min": 60,           # 等令牌超过这么久，build-slot 不运行命令、退出码 75；0 = 一直等
    # issue #35：几路共用的递增编号（数据库迁移等）。合流时撞号就把本路新建的文件顺延
    "sequences": {},                     # 名字 → glob（相对仓库根目录）
    "sequence_patterns": {},             # 名字 → 正则，第 1 组是编号；默认 ^(\d+)
    "sequence_renumber_command": "",     # 顺延之后在 lane worktree 里执行，改项目里引用编号的地方
    # issue #36：git 子模块。指针冲突时脚本在子模块里合并两边，ff 之后 submodule update
    "submodules": {},                    # 子模块路径 → 主线分支，或 {branch, push, branch_prefix, advance}（issue #41、#55）
    "submodule_manifests": {},           # 子模块路径 → [记录子模块提交号的文件]
    "submodule_manifest_command": "",    # 改兼容清单的命令；留空 = 把文件里的旧提交号换成合并结果
    "submodule_check_command": "",       # 自动合并子模块之后在 lane worktree 里执行（例如清单校验）
    # issue #45：合流验证和合流钩子
    "verify_when": "rebased",            # rebased = 只有 rebase 过的 lane 跑 verify_command；always = 每一路都跑
    "epic_verify_command": "",           # 一个 epic 最后一路收口之后、retro 之前在主 worktree 里跑一次
    "epic_verify_timeout_sec": 3600,
    "rebase_commit_check_command": "",   # 对 rebase 时内容变了的每个提交跑一次（临时 worktree 里）
    "integrate_hook_command": "",        # 每次合流在 lane 里执行，rebase 之后、build-verify 和 verify_command 之前
}

# Env vars a parent Claude Code session leaks into child processes. A worker is
# an independent session; inheriting these would tie it to the dispatcher's
# session (messaging socket, session id) instead of starting a fresh one.
SCRUB_ENV_PREFIXES = ("CLAUDECODE", "CLAUDE_CODE_SESSION", "CLAUDE_CODE_MESSAGING",
                      "CLAUDE_CODE_CHILD", "CLAUDE_CODE_ENTRYPOINT", "CLAUDE_PID",
                      "CLAUDE_PLUGIN_")


# --------------------------------------------------------------------------- utils

def now_iso() -> str:
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# issue #47: without core.quotePath=false git prints a non-ASCII path (a story key in
# Chinese) as "spec-2-8-about-\351\241\265.md" in status / diff / ls-files output, and
# nothing that compares paths recognises it.
GIT_PATH_OPTS = ("-c", "core.quotePath=false")


def git(args, cwd=None, env=None, check=False, raw=False):
    """raw=True: stdout stays bytes, for content that is written back somewhere.
    Otherwise undecodable bytes become U+FFFD: a diffstat cuts long paths to `...`
    by bytes, possibly in the middle of a Chinese character (issue #52)."""
    r = subprocess.run(["git", *GIT_PATH_OPTS, *args], cwd=cwd, env=env, capture_output=True)
    r.stderr = r.stderr.decode("utf-8", "replace")
    if not raw:
        r.stdout = r.stdout.decode("utf-8", "replace").replace("\r\n", "\n")
    if check and r.returncode != 0:
        raise SystemExit(f"STATUS=halt\nREASON=git {' '.join(args)} failed: {r.stderr.strip()}")
    return r


def die(reason: str, *extra: str, code: int = 1):
    print("STATUS=halt")
    print(f"REASON={reason}")
    for ln in extra:
        print(ln)
    sys.exit(code)


def read_json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def write_atomic(path: Path, data) -> None:
    """Write text or bytes through a temp file in the same directory + rename.
    A full disk (ENOSPC) or a kill mid-write leaves the old file as it was and
    no temp file behind (issue #31: a spec truncated to 0 bytes)."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        mode = path.stat().st_mode & 0o777
    except OSError:
        mode = None
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data if isinstance(data, bytes) else str(data).encode("utf-8"))
        if mode is not None:
            os.chmod(tmp, mode)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def write_json(path: Path, data) -> None:
    write_atomic(path, json.dumps(data, ensure_ascii=False, indent=2) + "\n")


def pid_alive(pid) -> bool:
    if not isinstance(pid, int) or pid <= 0:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


# ------------------------------------------------------------------ process identity
#
# A bare pid is not an identity: after a reboot or a long run the number can belong
# to an unrelated process. Every pid super-harness records is paired with the
# process start time, and "alive" means "alive AND started at the recorded time".

def proc_start_time(pid):
    """Opaque start-time token for pid, or None when it can't be determined."""
    if not isinstance(pid, int) or pid <= 0:
        return None
    try:
        with open(f"/proc/{pid}/stat", "rb") as f:
            data = f.read().decode("utf-8", "replace")
        # field 22 (starttime); fields after the ')' of comm start at field 3
        return "linux:" + data[data.rindex(")") + 2:].split()[19]
    except (OSError, ValueError, IndexError):
        pass
    try:
        r = subprocess.run(["ps", "-o", "lstart=", "-p", str(pid)], capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return None
    s = " ".join(r.stdout.split())
    return f"ps:{s}" if r.returncode == 0 and s else None


def proc_cmdline(pid):
    try:
        raw = Path(f"/proc/{pid}/cmdline").read_bytes()
        if raw:
            return raw.replace(b"\0", b" ").decode("utf-8", "replace")
    except OSError:
        pass
    try:
        r = subprocess.run(["ps", "-p", str(pid), "-o", "command="], capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return None
    return r.stdout.strip() if r.returncode == 0 and r.stdout.strip() else None


def proc_matches(pid, start, hints=()) -> bool:
    """pid is alive and is the process that was recorded. Start time decides when
    both sides have one; otherwise (records from older versions, no ps) fall back
    to the command line containing one of `hints`."""
    if not pid_alive(pid):
        return False
    cur = proc_start_time(pid)
    if start and cur:
        return start == cur
    if not hints:
        return True
    cmd = proc_cmdline(pid)
    if cmd is None:
        return True
    return any(h and h in cmd for h in hints)


def op_record(name: str) -> dict:
    pid = os.getpid()
    rec = {"name": name, "pid": pid, "pid_start": proc_start_time(pid), "started_at": now_iso()}
    fol = _follower()
    if fol:
        rec["follower"] = fol
    return rec


# issue #61: the dispatcher starts launch / integrate as a background Bash call, and
# Claude Code ends such a call (the whole process group) after its time limit, 30
# minutes by default. The worker died with it. These commands therefore run in a session
# of their own, writing to a file; the process the dispatcher started only copies that
# file to its stdout and passes the exit code on. When only the copier is killed, the
# work goes on: tick lists the lane under `orphaned` and `watch` wakes the dispatcher.
DETACHED_CMDS = ("launch", "integrate")


def _follower():
    pid = os.environ.get("SUPERH_FOLLOWER_PID") or ""
    return {"pid": int(pid), "pid_start": proc_start_time(int(pid))} if pid.isdigit() else None


def _unfollowed(rec) -> bool:
    """A detached run (op / proc record) whose copier is gone: nobody will be told when it ends."""
    fol = (rec or {}).get("follower")
    return bool(fol) and not proc_matches(fol.get("pid"), fol.get("pid_start"), ("superh",))


def _run_detached(ctx, a, argv) -> int:
    ctx.logs.mkdir(parents=True, exist_ok=True)
    out = ctx.logs / f"{a.key}.{a.cmd}.out"
    env = dict(os.environ, SUPERH_DETACHED="1", SUPERH_FOLLOWER_PID=str(os.getpid()), SUPERH_OUTPUT_FILE=str(out),
               SUPERH_LOCK_PID=str(lock_owner()["pid"]))
    with open(out, "wb") as f:
        p = subprocess.Popen([sys.executable, os.path.abspath(__file__), *argv], stdin=subprocess.DEVNULL, stdout=f,
                             stderr=subprocess.STDOUT, env=env, start_new_session=True)
    try:
        with open(out, "rb") as f:
            while True:
                ended = p.poll() is not None
                chunk = f.read()
                if chunk:
                    sys.stdout.buffer.write(chunk)
                    sys.stdout.buffer.flush()
                elif ended:
                    break
                else:
                    time.sleep(0.2)
    except KeyboardInterrupt:
        # somebody at a terminal: the work does not stop with this process
        print(f"\n{a.cmd} {a.key} 还在后台跑（pid {p.pid}），输出在 {out}。要停掉它：kill -TERM -- -{p.pid}", file=sys.stderr)
        return 130
    return p.returncode if p.returncode >= 0 else 128 - p.returncode


def op_live(op) -> bool:
    return bool(op) and proc_matches(op.get("pid"), op.get("pid_start"), ("superh",))


class Interrupted(BaseException):
    """SIGTERM / SIGHUP / SIGINT while a child process group is running."""

    def __init__(self, signum):
        super().__init__(signum)
        self.signum = signum


def _raise_interrupted(signum, _frame):
    raise Interrupted(signum)


def kill_group(pgid, leader_start=None, grace: float = 3.0) -> bool:
    """SIGTERM a process group, SIGKILL whatever is left after `grace` seconds.
    A live leader with a different start time means the number was reused: skip.
    (A pgid can't be handed out again while any member of the old group lives.)"""
    if not isinstance(pgid, int) or pgid <= 1:
        return False
    if leader_start and pid_alive(pgid):
        cur = proc_start_time(pgid)
        if cur and cur != leader_start:
            return False
    try:
        os.killpg(pgid, signal.SIGTERM)
    except (ProcessLookupError, PermissionError):
        return False
    deadline = time.monotonic() + grace
    while time.monotonic() < deadline:
        try:
            os.killpg(pgid, 0)
        except (ProcessLookupError, PermissionError):
            return True
        time.sleep(0.1)
    try:
        os.killpg(pgid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass
    return True


def _terminate_group(p, grace: float = 3.0):
    try:
        os.killpg(p.pid, signal.SIGTERM)
    except (ProcessLookupError, PermissionError):
        pass
    out = err = None
    try:
        out, err = p.communicate(timeout=grace)
    except subprocess.TimeoutExpired:
        pass
    try:
        os.killpg(p.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass
    if out is None:
        try:
            out, err = p.communicate(timeout=grace)
        except subprocess.TimeoutExpired:
            # something left the group and still holds the pipes: give up on output
            for s in (p.stdout, p.stderr):
                try:
                    s.close()
                except OSError:
                    pass
            p.wait()
    return out or "", err or ""


def run_group(argv, cwd, env=None, timeout=None, on_start=None) -> dict:
    """Run argv in its own session / process group. On timeout, or when this
    process is told to stop (SIGTERM/SIGHUP/SIGINT), the whole group is killed —
    subprocess.run(timeout=) would only kill `sh` and leave its children running.
    on_start(pid, start_time) runs right after spawn (to persist the pgid)."""
    old = {}
    for s in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT):
        try:
            old[s] = signal.signal(s, _raise_interrupted)
        except (ValueError, OSError):
            pass
    p = None
    try:
        p = subprocess.Popen(argv, cwd=cwd, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                             stderr=subprocess.PIPE, text=True, errors="replace", start_new_session=True)
        if on_start:
            on_start(p.pid, proc_start_time(p.pid))
        try:
            out, err = p.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            out, err = _terminate_group(p)
            return {"rc": None, "out": out, "err": err, "timed_out": True}
        return {"rc": p.returncode, "out": out or "", "err": err or "", "timed_out": False}
    except BaseException:
        if p is not None:
            _terminate_group(p)
        raise
    finally:
        for s, h in old.items():
            signal.signal(s, h)


# ----------------------------------------------------------------------- locations

class Ctx:
    """Resolved paths + config. Works from the main worktree or any lane worktree."""

    def __init__(self):
        r = git(["rev-parse", "--path-format=absolute", "--git-common-dir"])
        if r.returncode != 0:
            die("不在 git 仓库内")
        self.common = Path(r.stdout.strip())
        if self.common.name != ".git":
            die(f"不支持的仓库布局（common dir = {self.common}，需要非 bare 仓库）")
        self.root = self.common.parent
        self.state = self.common / "super-harness"
        self.lanes = self.state / "lanes"
        self.logs = self.state / "logs"
        self.harness_dir = self.root / ".claude" / "harness"
        self.harness_scripts = self.harness_dir / "scripts"
        self.config_path = self.harness_dir / "parallel.yaml"
        # super-harness 0.1.0 kept its config at .claude/super-harness/config.yaml.
        # Falling back to defaults would silently drop deps_overrides and let
        # stories that must be serial run in parallel, so refuse instead.
        self.legacy_config = self.root / ".claude" / "super-harness" / "config.yaml"
        if not self.config_path.exists() and self.legacy_config.exists():
            die("发现 0.1.0 的并行配置 .claude/super-harness/config.yaml，但没有 .claude/harness/parallel.yaml",
                "先跑 /super-harness:update（会把旧配置原样搬到新位置），或手工把旧文件复制成 .claude/harness/parallel.yaml")
        self.config = load_config(self.config_path)
        slots = (read_json(self.state / "run.json") or {}).get("max_slots")
        if isinstance(slots, int) and slots > 0:
            self.config["max_slots"] = slots
        wt_root = str(self.config.get("worktree_root") or "").strip()
        if wt_root:
            p = Path(wt_root).expanduser()
            self.wt_root = p if p.is_absolute() else (self.root / p).resolve()
        else:
            self.wt_root = self.root.parent / f"{self.root.name}.worktrees"
        self._harness = None

    # harness libs (deployed copy in the main worktree)
    def harness(self):
        if self._harness is None:
            if not (self.harness_scripts / "harness_spec.py").exists():
                die("没找到 .claude/harness/scripts/harness_spec.py：请先跑 /super-harness:init")
            sys.path.insert(0, str(self.harness_scripts))
            import harness_config  # noqa: E402
            import harness_spec  # noqa: E402
            self._harness = (harness_config, harness_spec)
        return self._harness

    def artifacts_rel(self) -> str:
        hc, _ = self.harness()
        p = Path(hc.get_artifacts_root())
        try:
            return str(p.resolve().relative_to(self.root.resolve()))
        except ValueError:
            return "_bmad-output/implementation-artifacts"

    def sprint_file(self) -> Path:
        """sprint-status.yaml; the harness's own ledger on a BMad 7.x project."""
        return self.root / self.artifacts_rel() / _bmad().ledger_name(self.root)

    def terminal(self):
        try:
            _, hs = self.harness()
            return tuple(hs.TERMINAL_STORY_STATUSES)
        except SystemExit:
            raise
        except Exception:
            return TERMINAL_FALLBACK

    def parked(self):
        """harness-project-config.yaml parked_statuses (issue #15)."""
        try:
            hc, _ = self.harness()
            return tuple(hc.get_parked_statuses())
        except SystemExit:
            raise
        except Exception:
            return ()

    def run_info(self) -> dict:
        return read_json(self.state / "run.json") or {}

    def scope(self):
        """issue #38: the epics this run is limited to (start-run --epic), or None."""
        v = self.run_info().get("epics")
        return set(v) if isinstance(v, list) and v else None

    def sprint_branch(self) -> str:
        b = self.run_info().get("sprint_branch")
        if b:
            return b
        r = git(["symbolic-ref", "--short", "HEAD"], cwd=self.root)
        return r.stdout.strip()

    def lane_path(self, key, kind="") -> Path:
        return self.lanes / f"{key}{'.' + kind if kind else ''}.json"

    def lane(self, key):
        return read_json(self.lane_path(key))

    def save_lane(self, lane):
        lane["updated_at"] = now_iso()
        write_json(self.lane_path(lane["key"]), lane)

    def all_lanes(self):
        out = {}
        if self.lanes.is_dir():
            for p in sorted(self.lanes.glob("*.json")):
                if p.name.count(".") != 1:  # skip .proc.json / .result.json
                    continue
                d = read_json(p)
                if d and d.get("key"):
                    out[d["key"]] = d
        return out


# ------------------------------------------------------------------ dispatcher lock
#
# One dispatcher per repository. `start-run` takes the lock for the long-lived
# process driving the run: the Claude Code session (CLAUDE_PID, exported into its
# Bash tool), or outside Claude Code the terminal session leader. Mutating
# subcommands refuse to run while another live owner holds it; a lock whose owner
# is gone (or whose pid now belongs to another process) is stale and reclaimed.

def lock_owner() -> dict:
    pid = None
    try:
        pid = int(os.environ.get("CLAUDE_PID") or 0) or None
    except ValueError:
        pid = None
    kind = "claude"
    if not pid or not pid_alive(pid):
        # a detached run has a session of its own; the lock belongs to the one that started it
        own = os.environ.get("SUPERH_LOCK_PID") or ""
        pid, kind = (int(own) if own.isdigit() and os.environ.get("SUPERH_DETACHED") else os.getsid(0)), "session"
    return {"pid": pid, "start": proc_start_time(pid), "kind": kind}


@contextmanager
def _guard(ctx, name: str):
    """Exclusive flock on state/<name>: serialises read-modify-write of a shared
    state file between superh processes (dispatcher, workers, the user's shell)."""
    ctx.state.mkdir(parents=True, exist_ok=True)
    fd = os.open(str(ctx.state / name), os.O_RDWR | os.O_CREAT, 0o644)
    try:
        if fcntl is not None:
            fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)


def _lock_guard(ctx):
    """Serialises read-check-write of the lock file between superh processes."""
    return _guard(ctx, ".lock.guard")


def _lock_live(lk) -> bool:
    if not lk:
        return False
    return proc_matches(lk.get("pid"), lk.get("start"), ("claude",) if lk.get("kind") == "claude" else ())


def _same_owner(lk, me) -> bool:
    if not lk or lk.get("pid") != me["pid"]:
        return False
    return not (lk.get("start") and me["start"]) or lk["start"] == me["start"]


def _print_locked(lk, what: str):
    print("STATUS=locked")
    print(f"REASON=另一个调度会话正在驱动这个仓库（{lk.get('kind')} pid {lk.get('pid')}，"
          f"{lk.get('acquired_at', '?')} 起），{what}")
    print(f"LOCK_PID={lk.get('pid')}")
    print(f"LOCK_SINCE={lk.get('acquired_at', '')}")
    print("HINT=在那个会话里继续；确认它已经不再调度（例如卡住、要换会话接手）后，"
          "征得用户同意再执行 superh.py start-run --take-over")


def check_lock(ctx, what: str):
    lk = read_json(ctx.state / LOCK_FILE)
    if not lk or _same_owner(lk, lock_owner()) or not _lock_live(lk):
        return
    _print_locked(lk, what)
    sys.exit(EXIT_BUSY)


# -------------------------------------------------------------------------- config

_DQ_ESCAPES = {"n": "\n", "t": "\t", "r": "\r", "0": "\0", "\\": "\\", '"': '"', "/": "/", " ": " ",
               "a": "\a", "b": "\b", "e": "\x1b", "f": "\f", "v": "\v"}


def _strip_comment(v: str) -> str:
    """Drop a trailing `# comment` (a `#` at the start or after whitespace),
    ignoring `#` inside quoted scalars. Quotes only open at the start of a token,
    so the apostrophe in a plain `it's` is just a character."""
    q = None
    i = 0
    while i < len(v):
        c = v[i]
        if q == "'":
            if c == "'":
                if v[i + 1:i + 2] == "'":
                    i += 2
                    continue
                q = None
        elif q == '"':
            if c == "\\":
                i += 2
                continue
            if c == '"':
                q = None
        elif c in ("'", '"') and (i == 0 or v[i - 1] in " \t[,"):
            q = c
        elif c == "#" and (i == 0 or v[i - 1] in " \t"):
            return v[:i].rstrip()
        i += 1
    return v.rstrip()


def _parse_quoted(v: str):
    """v starts with ' or ". Returns (value, rest-after-closing-quote), or None if
    the quote is never closed. Single quotes: '' is a literal '. Double quotes:
    the usual backslash escapes (\\n \\t \\" \\\\ \\xNN \\uNNNN ...)."""
    q = v[0]
    out = []
    i = 1
    while i < len(v):
        c = v[i]
        if q == "'":
            if c == "'":
                if v[i + 1:i + 2] == "'":
                    out.append("'")
                    i += 2
                    continue
                return "".join(out), v[i + 1:]
        else:
            if c == "\\" and i + 1 < len(v):
                n = v[i + 1]
                width = {"x": 2, "u": 4, "U": 8}.get(n)
                if width and re.fullmatch(r"[0-9A-Fa-f]{%d}" % width, v[i + 2:i + 2 + width]):
                    out.append(chr(int(v[i + 2:i + 2 + width], 16)))
                    i += 2 + width
                    continue
                out.append(_DQ_ESCAPES.get(n, "\\" + n))
                i += 2
                continue
            if c == '"':
                return "".join(out), v[i + 1:]
        out.append(c)
        i += 1
    return None


def _split_flow(inner: str) -> list:
    """Split a flow sequence body on commas that are not inside quotes or a nested
    `{...}` / `[...]`."""
    parts, cur, q, i, depth = [], [], None, 0, 0
    while i < len(inner):
        c = inner[i]
        if q:
            cur.append(c)
            if q == "'" and c == "'" and inner[i + 1:i + 2] == "'":
                cur.append("'")
                i += 2
                continue
            if q == '"' and c == "\\" and i + 1 < len(inner):
                cur.append(inner[i + 1])
                i += 2
                continue
            if c == q:
                q = None
        elif c in ("'", '"') and not "".join(cur).strip().split(":")[-1].strip():
            q = c
            cur.append(c)
        elif c in "{[":
            depth += 1
            cur.append(c)
        elif c in "}]":
            depth -= 1
            cur.append(c)
        elif c == "," and depth <= 0:
            parts.append("".join(cur))
            cur = []
        else:
            cur.append(c)
        i += 1
    parts.append("".join(cur))
    return parts


def _cfg_scalar(v: str):
    v = _strip_comment(v.strip())
    if v[:1] in ("'", '"'):
        parsed = _parse_quoted(v)
        if parsed is not None and not parsed[1].strip():
            return parsed[0]
        # malformed quoting: keep it literal rather than guess, minus a comment
        m = re.search(r"\s+#", v)
        return v[: m.start()].rstrip() if m else v
    low = v.lower()
    if low in ("true", "yes"):
        return True
    if low in ("false", "no"):
        return False
    if low in ("", "~", "null"):
        return None
    if v.startswith("[") and v.endswith("]"):
        inner = v[1:-1].strip()
        return [] if not inner else [_cfg_scalar(x) for x in _split_flow(inner)]
    if v == "{}":
        return {}
    if v.startswith("{") and v.endswith("}"):
        # flow map, one level: `{branch: main, push: origin}` (issue #41 submodules)
        fm = {}
        for part in _split_flow(v[1:-1]):
            kk, sep, vv = part.partition(":")
            if not sep or not kk.strip():
                return v
            fm[str(_cfg_scalar(kk))] = _cfg_scalar(vv)
        return fm
    if re.fullmatch(r"-?\d+", v):
        return int(v)
    return v


def parse_simple_yaml(text: str) -> dict:
    """Two levels: top-level scalars / lists / maps; map values may be scalars or lists.
    Keys may start with digits or CJK (story keys)."""
    out: dict = {}
    lines = text.splitlines()
    i = 0
    key_re = re.compile(r"^(\s*)([^\s:#][^:#]*?):(?:\s+(.*))?$")
    while i < len(lines):
        ln = lines[i]
        if not ln.strip() or ln.lstrip().startswith("#") or ln.startswith((" ", "\t")):
            i += 1
            continue
        m = key_re.match(ln)
        if not m:
            i += 1
            continue
        k, v = m.group(2).strip(), (m.group(3) or "").strip()
        if v and not v.startswith("#"):
            out[k] = _cfg_scalar(v)
            i += 1
            continue
        # nested block
        j = i + 1
        items: list = []
        sub: dict = {}
        cur_sub = None
        sub_ind = None
        while j < len(lines):
            s = lines[j]
            if not s.strip() or s.lstrip().startswith("#"):
                j += 1
                continue
            if not s.startswith((" ", "\t")):
                break
            st = s.strip()
            ind = len(s) - len(s.lstrip())
            deep = None if st.startswith("- ") else key_re.match(s)
            if deep is not None and cur_sub is not None and sub_ind is not None and ind > sub_ind \
                    and (sub.get(cur_sub) == [] or isinstance(sub.get(cur_sub), dict)):
                # a third level: `vendor/up:` followed by deeper `branch: main` lines (issue #41)
                if not isinstance(sub.get(cur_sub), dict):
                    sub[cur_sub] = {}
                sk, sv = deep.group(2).strip(), (deep.group(3) or "").strip()
                sub[cur_sub][sk] = _cfg_scalar(sv) if sv and not sv.startswith("#") else None
                j += 1
                continue
            if st.startswith("- "):
                val = _cfg_scalar(st[2:])
                if cur_sub is not None:
                    if not isinstance(sub.get(cur_sub), list):
                        sub[cur_sub] = []
                    sub[cur_sub].append(val)
                else:
                    items.append(val)
            else:
                mm = key_re.match(s)
                if mm:
                    sub_ind = ind
                    sk, sv = mm.group(2).strip(), (mm.group(3) or "").strip()
                    if sv and not sv.startswith("#"):
                        sub[sk] = _cfg_scalar(sv)
                        cur_sub = None
                    else:
                        sub[sk] = []
                        cur_sub = sk
            j += 1
        out[k] = sub if sub else (items if items else None)
        i = j
    return out


def load_config(path: Path) -> dict:
    cfg = dict(DEFAULT_CONFIG)
    if path.exists():
        user = parse_simple_yaml(path.read_text(encoding="utf-8"))
        for k, v in user.items():
            if v is None:
                continue
            cfg[k] = v
    try:
        cfg["max_slots"] = max(1, int(cfg.get("max_slots") or 1))
    except (TypeError, ValueError):
        cfg["max_slots"] = 1
    if cfg.get("no_deps_policy") not in ("serial", "epic-parallel"):
        cfg["no_deps_policy"] = "serial"
    if cfg.get("decision_mode") not in ("proceed", "ask"):
        cfg["decision_mode"] = "proceed"
    if cfg.get("blocked_policy") not in ("wait", "continue"):
        cfg["blocked_policy"] = "wait"
    if cfg.get("verify_when") not in ("rebased", "always"):
        cfg["verify_when"] = "rebased"
    for k, dflt in (("verify_timeout_retries", 1), ("env_timeout_sec", 600), ("epic_verify_timeout_sec", 3600)):
        try:
            cfg[k] = max(0, int(cfg.get(k) if cfg.get(k) is not None else dflt))
        except (TypeError, ValueError):
            cfg[k] = dflt
    for k in ("copy_paths", "link_paths", "story_env_names"):
        if not isinstance(cfg.get(k), list):
            cfg[k] = []
    if not isinstance(cfg.get("deps_overrides"), dict):
        cfg["deps_overrides"] = {}
    for k in ("resources", "resource_acquire", "resource_release"):
        v = cfg.get(k)
        cfg[k] = {str(kk).strip().strip("'\""): vv for kk, vv in v.items()} if isinstance(v, dict) else {}
    try:
        cfg["hook_timeout_sec"] = max(1, int(cfg.get("hook_timeout_sec") or 1800))
    except (TypeError, ValueError):
        cfg["hook_timeout_sec"] = 1800
    v = cfg.get("disk_check_paths")
    cfg["disk_check_paths"] = [str(x) for x in v if str(x).strip()] if isinstance(v, list) else \
        ([str(v)] if isinstance(v, str) and v.strip() else [])
    v = cfg.get("mem_min_available_gb")
    if str(v).strip().lower() in ("auto", "", "none"):
        cfg["mem_min_available_gb"] = "auto"
    else:
        try:
            cfg["mem_min_available_gb"] = max(0.0, float(v))
        except (TypeError, ValueError):
            cfg["mem_min_available_gb"] = "auto"
    for k, dflt in (("build_slots", 0), ("build_slot_wait_min", 60)):
        try:
            cfg[k] = max(0, int(cfg.get(k) if cfg.get(k) is not None else dflt))
        except (TypeError, ValueError):
            cfg[k] = dflt
    for k in ("sequences", "sequence_patterns"):
        v = cfg.get(k)
        cfg[k] = {str(kk).strip().strip("'\"").rstrip("/"): str(vv).strip()
                  for kk, vv in v.items() if vv not in (None, "")} if isinstance(v, dict) else {}
    # issue #41: `submodules` values are either the mainline branch (0.5.5) or
    # {branch, push, branch_prefix}. `submodules` stays path → branch for every
    # existing caller; the options go to `submodule_opts`.
    v = cfg.get("submodules")
    subs, opts = {}, {}
    for kk, vv in (v.items() if isinstance(v, dict) else ()):
        path = str(kk).strip().strip("'\"").rstrip("/")
        o = vv if isinstance(vv, dict) else {"branch": vv}
        br = str(o.get("branch") or "").strip()
        if not path or not br:
            continue
        subs[path] = br
        adv = o.get("advance") if isinstance(o.get("advance"), dict) else {}
        opts[path] = {"branch": br, "push": str(o.get("push") or "").strip(),
                      "branch_prefix": str(o.get("branch_prefix") or "").strip()}
        if adv:
            # issue #55: a non-bare repository on this machine that has the target
            # branch checked out cannot be pushed to; it is fast-forwarded in place
            opts[path].update(advance_mode=str(adv.get("mode") or "local-ff").strip(),
                              advance_repo=str(adv.get("repo") or "").strip(),
                              advance_branch=str(adv.get("branch") or br).strip())
    cfg["submodules"], cfg["submodule_opts"] = subs, opts
    v = cfg.get("submodule_manifests")
    cfg["submodule_manifests"] = {
        str(kk).strip().strip("'\"").rstrip("/"): [str(x) for x in (vv if isinstance(vv, list) else [vv]) if x]
        for kk, vv in v.items() if vv} if isinstance(v, dict) else {}
    v = cfg.get("disk_min_free_gb")
    if str(v).strip().lower() in ("auto", "", "none"):
        cfg["disk_min_free_gb"] = "auto"
    else:
        try:
            cfg["disk_min_free_gb"] = max(0.0, float(v))
        except (TypeError, ValueError):
            cfg["disk_min_free_gb"] = "auto"
    return cfg


# -------------------------------------------------------------------- sprint-status

ENTRY_FULL_RE = re.compile(r"^\s+([^\s:#]+):\s*(\S+)\s*(?:#.*)?$")
ENTRY_BLOCK_RE = re.compile(r"^(\s+)([^\s:#]+):\s*(?:#.*)?$")
NESTED_RE = re.compile(r"^\s+([A-Za-z_]+):\s*(.*?)\s*$")


def _clean_token(t: str) -> str:
    t = t.strip()
    m = re.search(r"\s+#", t)
    if m:
        t = t[: m.start()].strip()
    return t.strip("'\"")


def _bmad():
    """harness_bmad: everything that differs between BMad 6.x and 7.x (issue #64)."""
    here = str(Path(__file__).resolve().parent)
    if here not in sys.path:
        sys.path.insert(0, here)
    import harness_bmad  # noqa: E402
    return harness_bmad


def parse_sprint(path: Path):
    """Return (stories, epic_keys).

    stories: list of {key, status, deps} in file order; deps is None when the entry
    has no depends_on field (unknown), a list otherwise ([] = explicitly independent).
    epic_keys: {"epic-N": status, "epic-N-retrospective": status}.
    Mirrors sprint-status.py layout handling (single-line + block entries).
    BMad 7.x: the ticket tree rendered in the same layout; a story that must not be
    dispatched yet also has `gates` (not refined, hitl, unknown, …)."""
    hb = _bmad()
    v7 = hb.is_v7(hb.root_of(path))
    if not v7 and not path.exists():
        die(f"没找到 {path}：请先跑 bmad-sprint-planning")
    try:
        lines = hb.sprint_text(path).splitlines()
        gates = hb.gates(path)
    except hb.BmadError as e:
        die(f"读不了 ticket 树：{e}")
    entries = []
    in_block = False
    base = None
    cur = None
    dep_list_open = False
    dep_flow = None
    for line in lines:
        s = line.rstrip()
        if s.startswith("development_status:"):
            in_block = True
            continue
        if not in_block:
            continue
        if s and not s.startswith((" ", "\t", "#")):
            break
        if not s or s.lstrip().startswith("#"):
            continue
        indent = len(line) - len(line.lstrip())
        if base is None:
            base = indent
        if indent <= base:
            if dep_flow is not None:
                die(f"sprint-status.yaml 里 {cur['key']} 的 depends_on 列表没有闭合（缺 `]`）")
            dep_list_open = False
            cur = None
            m = ENTRY_FULL_RE.match(s)
            if m:
                entries.append({"key": m.group(1), "status": _clean_token(m.group(2)), "deps": None})
                continue
            m = ENTRY_BLOCK_RE.match(s)
            if m:
                cur = {"key": m.group(2), "status": None, "deps": None}
                entries.append(cur)
            continue
        if cur is None:
            continue
        st = s.strip()
        if dep_flow is not None:
            # depends_on: [a, b,  ← folded flow list (issue #33)
            dep_flow += " " + _clean_token(st)
            if "]" in dep_flow:
                inner = dep_flow[1:dep_flow.rfind("]")]
                cur["deps"] = [_clean_token(x) for x in inner.split(",") if _clean_token(x)]
                dep_flow = None
            continue
        if dep_list_open and st.startswith("- "):
            cur["deps"].append(_clean_token(st[2:]))
            continue
        dep_list_open = False
        m = NESTED_RE.match(s)
        if not m:
            continue
        name, val = m.group(1), m.group(2)
        if name == "status":
            cur["status"] = _clean_token(val)
        elif name == "depends_on":
            v = _clean_token(val) if not val.strip().startswith("[") else val.strip()
            m2 = re.search(r"\s+#", v)
            if m2 and not v.startswith("["):
                v = v[: m2.start()]
            if v.startswith("[") and "]" not in _clean_token(v):
                cur["deps"] = []
                dep_flow = _clean_token(v)
            elif v.startswith("["):
                inner = v[1:v.rfind("]")]
                cur["deps"] = [_clean_token(x) for x in inner.split(",") if _clean_token(x)]
            elif v in ("", None):
                cur["deps"] = []
                dep_list_open = True
            else:
                cur["deps"] = [_clean_token(v)]
    if dep_flow is not None:
        die(f"sprint-status.yaml 里 {cur['key']} 的 depends_on 列表没有闭合（缺 `]`）")
    stories, epics = [], {}
    for e in entries:
        if e["status"] is None:
            continue
        if e["key"].startswith("epic-"):
            epics[e["key"]] = e["status"]
        else:
            stories.append(e)
    # Top-level story_dependencies (issue #14) wins over a block's depends_on:
    # BMad 6.12.4's own scripts cannot read the block layout, so projects on it keep
    # development_status single-line and put the dependencies there instead.
    for k, deps in _story_dependencies("\n".join(lines)).items():
        hit = [s for s in stories if s["key"] == k] or (
            [s for s in stories if s["key"] in resolve_dep(k, stories)] if not k.startswith("epic-") else [])
        if len(hit) == 1:
            hit[0]["deps"] = list(deps)
    for s in stories:
        if gates.get(s["key"]):
            s["gates"] = gates[s["key"]]
    return stories, epics


def _harness_spec_mod():
    here = str(Path(__file__).resolve().parent)
    if here not in sys.path:
        sys.path.insert(0, here)
    import harness_spec  # noqa: E402
    return harness_spec


def _story_dependencies(text: str) -> dict:
    try:
        mod = _harness_spec_mod()
    except ImportError:
        return {}
    try:
        return mod.parse_story_dependencies(text)
    except AttributeError:
        return {}
    except ValueError as e:  # DependencyParseError: a dropped prerequisite would start a story too early
        die(f"sprint-status.yaml 的 story_dependencies 读不懂：{e}",
            "HINT=改成一行一条（`<story key>: [前置, ...]`）或 `- ` 列表后重跑；"
            "BMad retro 脚本折了行的，python3 .claude/harness/scripts/sprint-status.py flatten-deps 会把它合回一行")


def _is_external_dep(token) -> bool:
    try:
        return _harness_spec_mod().is_external_dep(token)
    except (ImportError, AttributeError):
        return str(token).startswith("ext-")


def epic_of(key: str):
    m = re.match(r"^(\d+)-", key)
    return int(m.group(1)) if m else None


def resolve_dep(token: str, stories) -> list:
    keys = [s["key"] for s in stories]
    if token in keys:
        return [token]
    m = re.fullmatch(r"epic-(\d+)", token)
    if m:
        n = int(m.group(1))
        return [k for k in keys if epic_of(k) == n]
    m = re.fullmatch(r"(\d+)[.\-](\d+[a-z]?)", token)
    if m:
        pre = f"{m.group(1)}-{m.group(2)}"
        return [k for k in keys if k == pre or k.startswith(pre + "-")]
    return []


def parse_epic_scope(spec: str) -> list:
    """`1`, `1-3`, `1~3`, `1..3`, `1,2,5`, `epic-2`, or a mix: sorted epic numbers.
    Raises ValueError on anything else."""
    s = re.sub(r"(?i)epic-?", "", str(spec or "").replace("，", ",").replace("～", "~"))
    s = re.sub(r"\s+", "", s)
    out = set()
    for part in s.split(","):
        if not part:
            continue
        m = re.fullmatch(r"(\d+)(?:(?:-|~|\.\.)(\d+))?", part)
        if not m:
            raise ValueError(f"看不懂 {part!r}")
        a, b = int(m.group(1)), int(m.group(2) or m.group(1))
        if b < a:
            raise ValueError(f"{part!r} 的范围是倒的")
        out |= set(range(a, b + 1))
    if not out:
        raise ValueError("没有给出 epic")
    return sorted(out)


def scope_text(epics) -> str:
    """[1, 2, 3, 5] → '1-3,5'."""
    xs = sorted(set(epics or ()))
    parts, i = [], 0
    while i < len(xs):
        j = i
        while j + 1 < len(xs) and xs[j + 1] == xs[j] + 1:
            j += 1
        parts.append(str(xs[i]) if i == j else f"{xs[i]}-{xs[j]}")
        i = j + 1
    return ",".join(parts)


# --------------------------------------------------------------------------- tags

def harness_tags(ctx) -> dict:
    """{key: set(tag suffixes)} for refs/tags/harness/<key>/<suffix>."""
    r = git(["tag", "-l", "harness/*"], cwd=ctx.root)
    out: dict = {}
    for t in r.stdout.splitlines():
        parts = t.strip().split("/")
        if len(parts) >= 3:
            out.setdefault("/".join(parts[1:-1]), set()).add(parts[-1])
    return out


# --------------------------------------------------------------------- resources
#
# issue #22: some stories need a machine-wide singleton (an integration
# environment, pinned benchmark cores). `deps_overrides` could only serialize
# them in a fixed order; `resources` says what each story occupies and tick never
# hands the same resource to two lanes at once. A lane holds its resources from
# prepare until it is merged (or abandoned); one that stopped and waits for a
# person keeps them, so a retry can't end up next to another user.
# `resource_acquire` runs before the first worker that needs the resource
# starts, `resource_release` once no unfinished story needs it any more.

RESOURCES_FILE = "resources.json"


def story_resources(cfg, key: str) -> set:
    out = set()
    for pat, names in (cfg.get("resources") or {}).items():
        if key == pat or fnmatch.fnmatchcase(key, str(pat)):
            if isinstance(names, str):
                names = [names]
            out |= {str(n).strip() for n in (names or []) if str(n).strip()}
    return out


def resource_holders(ctx, lanes) -> dict:
    """{resource: lane key} for lanes that still hold what they declared."""
    out = {}
    for k, l in sorted(lanes.items()):
        if l.get("phase") in ("done", "abandoned", "merged"):
            continue
        for r in story_resources(ctx.config, k):
            out.setdefault(r, k)
    return out


def _acquired(ctx) -> dict:
    d = read_json(ctx.state / RESOURCES_FILE)
    return d if isinstance(d, dict) else {}


def _acquire_resources(ctx, lane) -> dict:
    """Run resource_acquire for the lane's resources that are not up yet.
    {"ok": bool, "detail": str, "output": str}."""
    cmds = ctx.config.get("resource_acquire") or {}
    need = [r for r in sorted(story_resources(ctx.config, lane["key"])) if str(cmds.get(r) or "").strip()]
    if not need:
        return {"ok": True, "detail": "", "output": ""}
    timeout = int(ctx.config.get("hook_timeout_sec") or 1800)
    with _guard(ctx, ".resources.guard"):
        held = _acquired(ctx)
        for r in need:
            if r in held:
                continue
            res = _env_run(ctx, str(cmds[r]), lane, timeout)
            if res["timed_out"] or res["rc"] != 0:
                return {"ok": False, "output": (res["out"] + res["err"])[-3000:],
                        "detail": f"资源 {r} 的 resource_acquire 失败（{'超时' if res['timed_out'] else 'exit=' + str(res['rc'])}）"}
            held[r] = {"since": now_iso(), "by": lane["key"]}
            write_json(ctx.state / RESOURCES_FILE, held)
            print(f"RESOURCE_ACQUIRED={r}")
            lane.setdefault("notes", []).append(f"resource acquired: {r}")
    return {"ok": True, "detail": "", "output": ""}


def _release_resources(ctx, all_of_them: bool = False):
    """Release acquired resources nothing unfinished needs any more (or all of
    them at the end of the run)."""
    cmds = ctx.config.get("resource_release") or {}
    with _guard(ctx, ".resources.guard"):
        held = _acquired(ctx)
        if not held:
            return
        busy = set()
        if not all_of_them:
            stories, _ = parse_sprint(ctx.sprint_file())
            settled = set(ctx.terminal()) | set(ctx.parked())
            for st in stories:
                if st["status"] not in settled:
                    busy |= story_resources(ctx.config, st["key"])
            busy |= set(resource_holders(ctx, ctx.all_lanes()))
        for r in sorted(held):
            if r in busy:
                continue
            cmd = str(cmds.get(r) or "").strip()
            if cmd:
                res = _env_run(ctx, cmd, None, int(ctx.config.get("hook_timeout_sec") or 1800))
                if res["timed_out"] or res["rc"] != 0:
                    print(f"RESOURCE_RELEASE_FAILED={r}")
                    print(f"WARN=资源 {r} 的 resource_release 没有成功，它可能还占着："
                          f"{(res['out'] + res['err']).strip()[-300:]}")
                    continue
            held.pop(r, None)
            write_json(ctx.state / RESOURCES_FILE, held)
            print(f"RESOURCE_RELEASED={r}")


# ------------------------------------------------------------------ hooks (#26)

def _run_hook(ctx, name: str, cmd: str, lane=None, extra_env=None) -> bool:
    env = dict(os.environ, SUPERH_MAIN_ROOT=str(ctx.root), **(extra_env or {}))
    if lane:
        env.update(SUPERH_KEY=lane["key"], SUPERH_WORKTREE=str(lane.get("worktree", "")),
                   SUPERH_BRANCH=str(lane.get("branch", "")))
    timeout = int(ctx.config.get("hook_timeout_sec") or 1800)
    r = run_group(["sh", "-c", cmd], cwd=ctx.root, env=env, timeout=timeout,
                  on_start=_record_child(ctx, lane) if lane else None)
    if r["timed_out"] or r["rc"] != 0:
        print(f"HOOK={name} failed（{'超时 ' + str(timeout) + 's' if r['timed_out'] else 'exit=' + str(r['rc'])}）")
        print(f"WARN={name} 没有成功：{(r['out'] + r['err']).strip()[-300:]}")
        return False
    print(f"HOOK={name} ok")
    return True


def _lane_cleanup_hook(ctx, lane):
    cmd = str(ctx.config.get("lane_cleanup_command") or "").strip()
    if cmd and lane.get("worktree") and not lane.get("foreign"):
        _run_hook(ctx, "lane_cleanup_command", cmd, lane)


POST_EPIC_FILE = "post_epic.json"


def _post_epic_state(ctx) -> dict:
    d = read_json(ctx.state / POST_EPIC_FILE)
    if not isinstance(d, dict):
        d = {}
    d.setdefault("pending", [])
    d.setdefault("done", [])
    return d


# --------------------------------------------------------------------- disk space
#
# issue #31: three lanes sharing one build cache filled the root partition three
# times in one epic. Below disk_min_free_gb tick hands out no new lane and no
# integrate; disk_cleanup_command (if set) runs once per low-space episode while
# no lane is working; a lane that died on ENOSPC gets its own stage (disk_full)
# and is retried once space is back.

def _disk_paths(ctx) -> list:
    raw = ctx.config.get("disk_check_paths") or []
    out = []
    for r in raw:
        p = Path(str(r)).expanduser()
        out.append(p if p.is_absolute() else ctx.root / p)
    return out or [ctx.wt_root, ctx.root]


def _existing(p: Path) -> Path:
    while not p.exists() and p != p.parent:
        p = p.parent
    return p


# disk_min_free_gb: auto — 10G, but never more than this share of the partition:
# an empty 9.8G tmpfs must not read as "low" forever.
DISK_AUTO_GB = 10.0
DISK_AUTO_SHARE = 0.10


def _free_gb(p: Path) -> tuple[float, float]:
    """(free, size) in GB."""
    st = os.statvfs(str(p))
    size = st.f_blocks * st.f_frsize / 1024 ** 3
    fake = os.environ.get("SUPERH_TEST_DISK_FREE_GB")  # tests only
    if fake:
        return float(fake), size
    return st.f_bavail * st.f_frsize / 1024 ** 3, size


def disk_state(ctx, update: bool = False) -> dict:
    """Free space on every checked filesystem (one entry per device).
    update=True (tick): space back above the threshold ends the low-space
    episode, so disk_cleanup_command may run again the next time it runs low."""
    conf = ctx.config.get("disk_min_free_gb")
    auto = conf == "auto"
    try:
        fixed = 0.0 if auto else float(conf or 0)
    except (TypeError, ValueError):
        fixed = 0.0
    if not auto and fixed <= 0:
        return {"enabled": False, "ok": True, "min_free_gb": 0, "paths": [], "low": []}
    seen, entries = set(), []
    for p in _disk_paths(ctx):
        e = _existing(p)
        try:
            dev = os.stat(str(e)).st_dev
            free, size = _free_gb(e)
        except (OSError, ValueError):
            continue
        if dev in seen:
            continue
        seen.add(dev)
        need = round(min(DISK_AUTO_GB, size * DISK_AUTO_SHARE), 1) if auto else fixed
        entries.append({"path": str(p), "free_gb": round(free, 1), "min_free_gb": need, "low": free < need})
    low = [x for x in entries if x["low"]]
    ds = {"enabled": True, "ok": not low, "min_free_gb": conf if auto else fixed, "paths": entries, "low": low}
    if update and ds["ok"]:
        st = read_json(ctx.state / DISK_FILE) or {}
        if st.get("cleanup_ran"):
            st.pop("cleanup_ran", None)
            st["recovered_at"] = now_iso()
            try:
                write_json(ctx.state / DISK_FILE, st)
            except OSError:
                pass
    return ds


def _gb(x) -> str:
    return f"{x:g}G" if isinstance(x, (int, float)) else str(x)


def disk_text(ds) -> str:
    rows = ds["low"] or ds["paths"]
    return "、".join(f"{x['path']} 剩 {_gb(x['free_gb'])}（阈值 {_gb(x['min_free_gb'])}）" for x in rows) + \
        f"，disk_min_free_gb={_gb(ds['min_free_gb'])}"


def _disk_gate(ctx, what: str):
    """None when there is room; otherwise print STATUS=disk-low and return EXIT_DISK.
    Nothing about the lane is changed: tick hands the step out again once space is back."""
    ds = disk_state(ctx)
    if ds["ok"]:
        return None
    print("STATUS=disk-low")
    print(f"REASON=磁盘余量低于阈值：{disk_text(ds)}，{what}")
    for x in ds["low"]:
        print(f"DISK_FREE={x['path']} {_gb(x['free_gb'])}")
    return EXIT_DISK


def _tail(path, n: int = 65536) -> str:
    try:
        with open(path, "rb") as f:
            f.seek(0, os.SEEK_END)
            f.seek(max(0, f.tell() - n))
            return f.read().decode("utf-8", "replace")
    except (OSError, TypeError):
        return ""


def _disk_evidence(ctx, proc, res, logs: bool) -> str:
    """Why a failed / lost worker looks like a full disk, or "".
    logs=False (the worker reported blocked / failed itself): only its own words
    count, not its build output, which may legitimately print ENOSPC."""
    texts = [(proc or {}).get("result_text") or "", (proc or {}).get("log_write_error") or ""]
    if res:
        texts += [res.get("summary") or "", res.get("halt") or ""]
    if logs and proc and proc.get("log"):
        log = str(proc["log"])
        texts += [_tail(log), _tail(log.replace(".stream.jsonl", ".stderr.log"))]
    m = ENOSPC_RE.search("\n".join(texts))
    if m:
        return f"输出里有「{m.group(0)}」"
    if (proc or {}).get("disk_low_at_exit"):
        return f"worker 退出时磁盘余量不足：{proc['disk_low_at_exit']}"
    if logs:
        ds = disk_state(ctx)
        if not ds["ok"]:
            return f"磁盘余量现在低于阈值：{disk_text(ds)}"
    return ""


def _try_write_json(path: Path, data) -> bool:
    """write_json that survives a full disk: the caller keeps running and tries again later."""
    try:
        write_json(path, data)
        return True
    except OSError:
        return False


def cmd_disk(ctx, a):
    ds = disk_state(ctx)
    if a.json:
        print(json.dumps(ds, ensure_ascii=False, indent=2))
        return 0
    if not ds["enabled"]:
        print("DISK=off（disk_min_free_gb=0，不检查）")
        return 0
    print(f"DISK={'ok' if ds['ok'] else 'low'}")
    for x in ds["paths"]:
        print(f"DISK_FREE={x['path']} {_gb(x['free_gb'])} 阈值 {_gb(x['min_free_gb'])}{' (低于阈值)' if x['low'] else ''}")
    print(f"MIN_FREE={_gb(ds['min_free_gb'])}")
    return 0


def cmd_disk_cleanup(ctx, _a):
    """Run disk_cleanup_command once while space is low and no lane is working
    (a cleanup that deletes a shared build cache under a compiling lane breaks it;
    issue #31). After one run it waits for space to come back above the threshold
    before it can run again, so a cleanup that frees too little doesn't loop."""
    cmd = str(ctx.config.get("disk_cleanup_command") or "").strip()
    if not cmd:
        print("STATUS=skip")
        print("REASON=parallel.yaml 没有配 disk_cleanup_command")
        return 0
    ds = disk_state(ctx)
    if ds["ok"]:
        print("STATUS=skip")
        print(f"REASON=磁盘余量够用：{disk_text(ds)}")
        return 0
    st = read_json(ctx.state / DISK_FILE) or {}
    if st.get("cleanup_ran"):
        print("STATUS=skip")
        print(f"REASON=这次余量不足已经执行过一次 disk_cleanup_command（{st['cleanup_ran'].get('at', '')}），"
              "余量仍不够；需要人工腾出空间")
        return 0
    lanes = ctx.all_lanes()
    busy = sorted(k for k, l in lanes.items() if lane_stage(ctx, l)[0] == "working" or op_live(l.get("op")))
    if busy:
        print("STATUS=deferred")
        print(f"REASON=还有 {len(busy)} 路在跑（{', '.join(busy)}），等它们结束再清理")
        return 0
    before = disk_text(ds)
    ok = _run_hook(ctx, "disk_cleanup_command", cmd, None,
                   {"SUPERH_DISK_PATHS": os.pathsep.join(x["path"] for x in ds["low"]),
                    "SUPERH_DISK_MIN_FREE_GB": _gb(ds["low"][0]["min_free_gb"]).rstrip("G")})
    after = disk_state(ctx)
    st = read_json(ctx.state / DISK_FILE) or {}
    st["cleanup_ran"] = {"at": now_iso(), "ok": ok, "before": before, "after": disk_text(after)}
    _try_write_json(ctx.state / DISK_FILE, st)
    if after["ok"]:
        st.pop("cleanup_ran", None)
        st["recovered_at"] = now_iso()
        _try_write_json(ctx.state / DISK_FILE, st)
    print("STATUS=ok")
    print(f"DISK_CLEANUP={'ok' if ok else 'failed'}")
    print(f"DISK={'ok' if after['ok'] else 'low'}")
    for x in after["paths"]:
        print(f"DISK_FREE={x['path']} {_gb(x['free_gb'])}")
    return 0


# ------------------------------------------------------------------ memory
#
# issue #34: on a 19G machine three lanes compiling Rust in containers ran memory
# so low that the host reclaimed the dispatcher session's background shells, and
# the workers under them went with it. That read as `crashed`, which is retried
# at once, at the same concurrency, into the same squeeze. Now:
#   - below mem_min_available_gb (MemAvailable) tick hands out no new lane;
#   - launch samples MemAvailable while the worker runs (<KEY>.mem.json); a worker
#     that vanished without a report while memory was low (and, when its exit
#     signal is known, was SIGKILLed) is `reclaimed`, not `crashed`;
#   - reclaimed lanes are requeued once memory is back, one at a time.

MEM_FILE = "mem.json"
# mem_min_available_gb: auto — 10% of MemTotal, at most 4G
MEM_AUTO_GB = 4.0
MEM_AUTO_SHARE = 0.10
MEM_SAMPLE_SEC = 10
# samples this close to the worker's end count as "memory was low when it died"
MEM_RECENT_SEC = 120
MAX_MEM_RETRIES = 2
# after one reclaimed lane is requeued, the next waits this long: the first one
# has to get going (and start compiling) before memory can be judged again
MEM_RETRY_STAGGER_SEC = 600
MEM_WAIT_TIMEOUT_SEC = 1800


def _meminfo():
    """(available_gb, total_gb) from /proc/meminfo, or None (not Linux)."""
    fake = os.environ.get("SUPERH_TEST_MEM_AVAIL_GB")  # tests only
    if fake:
        return float(fake), float(os.environ.get("SUPERH_TEST_MEM_TOTAL_GB") or 16)
    try:
        vals = {}
        with open("/proc/meminfo", encoding="ascii", errors="replace") as f:
            for ln in f:
                k, _, rest = ln.partition(":")
                if k in ("MemAvailable", "MemTotal"):
                    vals[k] = int(rest.split()[0]) / 1024 ** 2   # kB → GB
        return vals["MemAvailable"], vals["MemTotal"]
    except (OSError, KeyError, ValueError, IndexError):
        return None


def mem_threshold(ctx, total_gb: float) -> float:
    conf = ctx.config.get("mem_min_available_gb")
    if conf == "auto":
        return round(min(MEM_AUTO_GB, total_gb * MEM_AUTO_SHARE), 1)
    try:
        return max(0.0, float(conf or 0))
    except (TypeError, ValueError):
        return 0.0


def mem_state(ctx) -> dict:
    conf = ctx.config.get("mem_min_available_gb")
    mi = _meminfo()
    if mi is None:
        return {"enabled": False, "ok": True, "min_available_gb": conf, "available_gb": None, "total_gb": None,
                "note": "读不到 /proc/meminfo，不检查"}
    avail, total = mi
    need = mem_threshold(ctx, total)
    if need <= 0:
        return {"enabled": False, "ok": True, "min_available_gb": 0, "available_gb": round(avail, 1),
                "total_gb": round(total, 1)}
    return {"enabled": True, "ok": avail >= need, "min_available_gb": need, "conf": conf,
            "available_gb": round(avail, 1), "total_gb": round(total, 1)}


def mem_text(ms) -> str:
    return (f"可用内存 {_gb(ms.get('available_gb'))} / 共 {_gb(ms.get('total_gb'))}"
            f"（mem_min_available_gb={_gb(ms.get('min_available_gb'))}）")


def _mem_gate(ctx, what: str):
    ms = mem_state(ctx)
    if ms["ok"]:
        return None
    print("STATUS=mem-low")
    print(f"REASON={mem_text(ms)}，低于阈值，{what}")
    return EXIT_DISK


class _MemSampler:
    """Background thread in `launch`: MemAvailable every MEM_SAMPLE_SEC into
    lanes/<KEY>.mem.json. If launch itself is killed, the file still says how
    much memory was left just before."""

    def __init__(self, ctx, key, attempt):
        import threading
        self.ctx, self.key, self.attempt = ctx, key, attempt
        self.path = ctx.lane_path(key, "mem")
        self.rec = {"key": key, "attempt": attempt, "samples": [], "min_gb": None, "min_at": None}
        self.stop_evt = threading.Event()
        self.thread = threading.Thread(target=self._run, daemon=True)

    def sample(self):
        mi = _meminfo()
        if mi is None:
            return None
        avail = round(mi[0], 2)
        now = time.time()
        s = self.rec["samples"]
        s.append([round(now, 1), avail])
        del s[:-int(MEM_RECENT_SEC / MEM_SAMPLE_SEC) - 2]
        if self.rec["min_gb"] is None or avail < self.rec["min_gb"]:
            self.rec["min_gb"], self.rec["min_at"] = avail, now_iso()
        self.rec["total_gb"] = round(mi[1], 1)
        _try_write_json(self.path, self.rec)
        return avail

    def _run(self):
        while not self.stop_evt.wait(MEM_SAMPLE_SEC):
            self.sample()

    def start(self):
        self.sample()
        self.thread.start()

    def stop(self):
        self.stop_evt.set()
        self.thread.join(timeout=5)
        return self.sample()


def _reclaim_evidence(ctx, proc) -> str:
    """Why a worker that went away without reporting looks reclaimed for memory, or ""."""
    if not proc:
        return ""
    rc = proc.get("exit_code")
    if isinstance(rc, int) and rc >= 0:
        return ""          # it exited on its own; reclaim kills with a signal
    if isinstance(rc, int) and rc != -signal.SIGKILL:
        return ""          # killed, but not the way memory pressure kills
    killed = "，被 SIGKILL 结束" if rc == -signal.SIGKILL else ""
    mi = _meminfo()
    total = mi[1] if mi else 0
    rec = read_json(ctx.lane_path(proc.get("key", ""), "mem")) or {}
    if rec.get("attempt") == proc.get("attempt") and rec.get("samples"):
        need = mem_threshold(ctx, total or float(rec.get("total_gb") or 0))
        if need <= 0:
            return ""
        samples = rec["samples"]
        end = samples[-1][0]
        recent = [a for t, a in samples if end - t <= MEM_RECENT_SEC]
        low = min(recent) if recent else None
        if low is not None and low < need:
            return f"最后 {MEM_RECENT_SEC // 60} 分钟里可用内存最低 {_gb(low)}（阈值 {_gb(need)}）{killed}"
        return ""
    ms = mem_state(ctx)
    if not ms["ok"]:
        return f"{mem_text(ms)}，现在仍低于阈值{killed}"
    return ""


def _iso_age(ts) -> float:
    try:
        t = datetime.datetime.strptime(str(ts), "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=datetime.timezone.utc)
    except ValueError:
        return float("inf")
    return (datetime.datetime.now(datetime.timezone.utc) - t).total_seconds()


def mem_retry_plan(ctx, lanes, stages) -> dict:
    """Which reclaimed lane may be requeued now (at most one), and why the others wait."""
    reclaimed = sorted(k for k, (s, _) in stages.items() if s == "reclaimed")
    auto = [k for k in reclaimed if int(lanes[k].get("mem_retries") or 0) < MAX_MEM_RETRIES]
    ms = mem_state(ctx)
    warm = sorted(k for k, l in lanes.items()
                  if l.get("mem_retry_at") and _iso_age(l["mem_retry_at"]) < MEM_RETRY_STAGGER_SEC
                  and stages.get(k, ("", ""))[0] in ("queued", "preparing", "working"))
    retry = auto[:1] if auto and ms["ok"] and not warm else []
    return {"reclaimed": reclaimed, "auto": auto, "retry": retry, "warm": warm, "mem": ms}


def _mem_wait_live(ctx) -> bool:
    w = (read_json(ctx.state / MEM_FILE) or {}).get("wait") or {}
    return proc_matches(w.get("pid"), w.get("pid_start"), ("superh",))


def cmd_mem(ctx, a):
    ms = mem_state(ctx)
    if a.json:
        print(json.dumps(ms, ensure_ascii=False, indent=2))
        return 0
    if not ms["enabled"]:
        print(f"MEM=off（{ms.get('note') or 'mem_min_available_gb=0，不检查'}）")
        return 0
    print(f"MEM={'ok' if ms['ok'] else 'low'}")
    print(f"MEM_AVAILABLE={_gb(ms['available_gb'])}")
    print(f"MEM_TOTAL={_gb(ms['total_gb'])}")
    print(f"MIN_AVAILABLE={_gb(ms['min_available_gb'])}")
    return 0


def cmd_mem_wait(ctx, a):
    """Run in the background by the dispatcher (next_action=mem-wait): returns once
    memory is back above the threshold and the last requeued reclaimed lane had
    MEM_RETRY_STAGGER_SEC to get going, so the dispatcher is woken to tick again."""
    st = read_json(ctx.state / MEM_FILE) or {}
    if _mem_wait_live(ctx):
        print("STATUS=busy")
        print(f"REASON=已经有一个 mem-wait 在等（pid {st['wait'].get('pid')}）")
        return EXIT_BUSY
    pid = os.getpid()
    st["wait"] = {"pid": pid, "pid_start": proc_start_time(pid), "since": now_iso()}
    _try_write_json(ctx.state / MEM_FILE, st)
    timeout = float(a.timeout)
    interval = max(0.2, float(a.interval))
    t0 = time.time()
    try:
        while True:
            lanes = ctx.all_lanes()
            stages = {k: lane_stage(ctx, l) for k, l in lanes.items()}
            plan = mem_retry_plan(ctx, lanes, stages)
            if plan["mem"]["ok"] and not plan["warm"]:
                print("STATUS=ok")
                print(f"MEM=ok（{mem_text(plan['mem'])}）")
                return 0
            if time.time() - t0 >= timeout:
                print("STATUS=timeout")
                why = mem_text(plan["mem"]) if not plan["mem"]["ok"] else \
                    f"刚重排的 {', '.join(plan['warm'])} 还在启动观察期"
                print(f"REASON=等了 {int(timeout)} 秒：{why}")
                return 0
            time.sleep(interval)
    finally:
        cur = read_json(ctx.state / MEM_FILE) or {}
        if (cur.get("wait") or {}).get("pid") == pid:
            cur.pop("wait", None)
            _try_write_json(ctx.state / MEM_FILE, cur)


# ------------------------------------------------------------------ rate limits
#
# issue #45: a worker whose own session hits the API rate limit exits with a
# `result` event like {"is_error": true, "api_error_status": 429, "result":
# "You've hit your weekly limit · resets Nov 19, 1am (Asia/Singapore)"}. It never
# reports, so it used to read as `failed`. Such a lane is `rate_limited` with the
# time it may run again; tick offers `rate-retry` once that time has come:
#   server  ("Server is temporarily limiting requests ... Retry after <time>"):
#           every lane whose time has come is requeued;
#   weekly  (an account usage limit: "hit your weekly limit", "hit your limit"):
#           one lane is requeued first; once it has been working RATE_PROBE_SEC
#           without hitting the limit again the others follow.
# One lane hitting a limit holds nothing else back. Two or more hitting the weekly
# limit within RATE_STORM_SEC of each other stop new lanes until the earliest of
# their reset times (next_action=rate-wait in between).

RATE_FILE = "rate.json"
RATE_DEFAULT_SEC = 3600          # no reset time in the message: try again in an hour
RATE_PROBE_SEC = 300             # a weekly probe that keeps working this long lets the others go
RATE_STORM_SEC = 1800            # two weekly hits this close together stop new lanes
RATE_WAIT_TIMEOUT_SEC = 3600
RATE_STRONG_RE = re.compile(r"hit your (?:weekly |usage |session |daily |monthly )?limit|temporarily limiting requests",
                            re.I)
# with is_error only: an API error about rate limiting (the story itself may be about rate limits)
RATE_WEAK_RE = re.compile(r"API Error.*(?:rate[ _-]?limit|too many requests|\b429\b)|rate_limit_error", re.I)
RATE_SERVER_RE = re.compile(r"temporarily limiting requests|not your usage limit|retry after", re.I)
_MONTHS = {m: i + 1 for i, m in enumerate(("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct",
                                            "nov", "dec"))}


def _iso(dt) -> str:
    return dt.astimezone(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_iso(ts):
    try:
        return datetime.datetime.strptime(str(ts), "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=datetime.timezone.utc)
    except ValueError:
        return None


def _tz(name):
    if name:
        try:
            from zoneinfo import ZoneInfo
            return ZoneInfo(name.strip())
        except Exception:  # unknown zone, no tzdata: fall back to the local zone
            pass
    return datetime.datetime.now().astimezone().tzinfo


def _parse_reset(text: str, now):
    """The time a rate-limit message says the limit lifts, as an aware datetime, or None.
    "Retry after 2026-11-18 11:00:02 (Asia/Singapore)" / "resets Nov 19, 1am (Asia/Singapore)"
    / "resets 6pm (Europe/London)"."""
    m = re.search(r"retry after (\d{4}-\d{2}-\d{2})[ T](\d{1,2}):(\d{2})(?::(\d{2}))?\s*(?:\(([^)]+)\))?", text, re.I)
    if m:
        tz = _tz(m.group(5))
        try:
            d = datetime.date.fromisoformat(m.group(1))
            return datetime.datetime(d.year, d.month, d.day, int(m.group(2)), int(m.group(3)),
                                     int(m.group(4) or 0), tzinfo=tz)
        except ValueError:
            return None
    m = re.search(r"resets?\s+(?:on\s+)?(?:([A-Za-z]{3})[a-z]*\.?\s+(\d{1,2}),?\s+)?(?:at\s+)?(\d{1,2})(?::(\d{2}))?\s*([ap]m)"
                  r"\s*(?:\(([^)]+)\))?", text, re.I)
    if not m:
        return None
    tz = _tz(m.group(6))
    hour = int(m.group(3)) % 12 + (12 if m.group(5).lower() == "pm" else 0)
    minute = int(m.group(4) or 0)
    local_now = now.astimezone(tz)
    try:
        if m.group(1):
            month = _MONTHS.get(m.group(1).lower())
            if not month:
                return None
            dt = datetime.datetime(local_now.year, month, int(m.group(2)), hour, minute, tzinfo=tz)
            # no year in the message: the reading closest to now (Dec message, Jan reset)
            if dt < local_now - datetime.timedelta(days=180):
                dt = dt.replace(year=dt.year + 1)
            elif dt > local_now + datetime.timedelta(days=180):
                dt = dt.replace(year=dt.year - 1)
            return dt
        dt = local_now.replace(hour=hour, minute=minute, second=0, microsecond=0)
        return dt if dt > local_now else dt + datetime.timedelta(days=1)
    except ValueError:
        return None


def rate_limit_info(evt, at=None):
    """{kind, until, at, text, parsed} when a worker's final `result` event is a rate
    limit, else None. kind: server (the API is limiting everyone; try again at the
    time given) or weekly (this account's usage limit)."""
    if not isinstance(evt, dict):
        return None
    text = str(evt.get("result") or "")
    is_429 = str(evt.get("api_error_status")) == "429"
    if not (is_429 or RATE_STRONG_RE.search(text) or (evt.get("is_error") and RATE_WEAK_RE.search(text))):
        return None
    now = at or datetime.datetime.now(datetime.timezone.utc)
    kind = "server" if RATE_SERVER_RE.search(text) or not RATE_STRONG_RE.search(text) else "weekly"
    until = _parse_reset(text, now)
    parsed = until is not None and until > now
    if not parsed:
        until = now + datetime.timedelta(seconds=RATE_DEFAULT_SEC)
    line = next((ln.strip() for ln in reversed(text.strip().splitlines()) if ln.strip()), "")
    return {"kind": kind, "until": _iso(until), "at": _iso(now), "parsed": parsed, "text": line[:300]}


def _last_result_event(log) -> dict:
    for ln in reversed(_tail(log).splitlines()):
        if '"result"' not in ln:
            continue
        try:
            evt = json.loads(ln)
        except ValueError:
            continue
        if isinstance(evt, dict) and evt.get("type") == "result":
            return evt
    return {}


def _rate_limit_of(ctx, lane, proc):
    """The rate limit that ended this lane's current attempt, or None."""
    if not proc:
        return None
    if lane.get("rate_limit_attempt") == proc.get("attempt") and lane.get("rate_limit_until"):
        return {"kind": lane.get("rate_limit_kind") or "server", "until": lane["rate_limit_until"],
                "at": lane.get("rate_limited_at") or proc.get("ended_at") or now_iso(),
                "text": lane.get("rate_limit_text") or ""}
    if "rate_limit" in proc:
        return proc["rate_limit"]       # launch saw the final event itself
    end = _parse_iso(proc.get("ended_at"))
    if "is_error" in proc:              # recorded by a launch older than this check
        return rate_limit_info({"result": proc.get("result_text"), "is_error": proc.get("is_error"),
                                "api_error_status": proc.get("api_error_status")}, end)
    evt = _last_result_event(proc.get("log")) if proc.get("log") else {}
    if not evt:
        return None
    if end is None:
        try:
            end = datetime.datetime.fromtimestamp(Path(proc["log"]).stat().st_mtime, datetime.timezone.utc)
        except (OSError, KeyError):
            end = None
    return rate_limit_info(evt, end)


def _local_time(ts) -> str:
    dt = _parse_iso(ts)
    return dt.astimezone().strftime("%Y-%m-%d %H:%M") if dt else str(ts)


def rate_limit_detail(rl) -> str:
    what = "账号用量上限" if rl.get("kind") == "weekly" else "服务端限流"
    return f"限流，{_local_time(rl.get('until'))} 后可续跑（{what}：{str(rl.get('text') or '')[:160]}）"


def rate_plan(ctx, lanes, stages) -> dict:
    """Which rate-limited lanes may be requeued now, and whether new lanes wait."""
    now = datetime.datetime.now(datetime.timezone.utc)
    limited = {}
    for k, (s, _) in stages.items():
        if s != "rate_limited":
            continue
        rl = _rate_limit_of(ctx, lanes[k], read_json(ctx.lane_path(k, "proc")))
        if rl:
            limited[k] = dict(rl, until_dt=_parse_iso(rl["until"]) or now, at_dt=_parse_iso(rl["at"]) or now)
    weekly = {k: v for k, v in limited.items() if v["kind"] == "weekly"}
    # a later weekly hit means the account was still limited then: earlier hits wait for it too
    for k, v in limited.items():
        v["eff"] = v["until_dt"]
        if k in weekly:
            v["eff"] = max([v["until_dt"]] + [w["until_dt"] for w in weekly.values() if w["at_dt"] >= v["at_dt"]])
    # probes: lanes requeued after a weekly limit
    warming, passed_at = [], None
    for k, l in lanes.items():
        if l.get("rate_retry_kind") != "weekly" or l.get("phase") == "abandoned":
            continue
        s = stages.get(k, ("", ""))[0]
        if l.get("rate_retry_pending"):
            warming.append(k)
            continue
        pa = l.get("rate_probe_attempt")
        if pa is None or s == "rate_limited":
            continue
        proc = read_json(ctx.lane_path(k, "proc")) or {}
        if s in ("working", "preparing") and proc.get("attempt") == pa \
                and _iso_age(proc.get("started_at")) < RATE_PROBE_SEC:
            warming.append(k)
            continue
        if proc.get("attempt") == pa or s == "done":
            t = _parse_iso(l.get("rate_retry_at"))
            if t and (passed_at is None or t > passed_at):
                passed_at = t
    retry = [k for k, v in limited.items() if k not in weekly and v["eff"] <= now]
    due = sorted((k for k, v in weekly.items() if v["eff"] <= now), key=lambda k: (weekly[k]["at_dt"], k))
    released = [k for k in due if passed_at and passed_at >= weekly[k]["at_dt"]]
    retry += released
    rest = [k for k in due if k not in released]
    probe = rest[:1] if rest and not warming else []
    retry += probe
    # a probe still warming up keeps its hit in the count: new lanes wait until it got through
    hits = sorted([v["at_dt"] for v in weekly.values()]
                  + [t for t in (_parse_iso(lanes[k].get("rate_limited_at")) for k in warming) if t])
    storm = any((b - a).total_seconds() <= RATE_STORM_SEC for a, b in zip(hits, hits[1:]))
    nxt = min((v["eff"] for k, v in limited.items() if k not in retry), default=None)
    return {"limited": sorted(limited), "retry": sorted(set(retry)), "probe": probe, "warming": sorted(warming),
            "hold": storm, "next_at": _iso(nxt) if nxt else None,
            "info": {k: {"kind": v["kind"], "until": _iso(v["eff"]), "at": v["at"]} for k, v in limited.items()}}


def _rate_wait_live(ctx) -> bool:
    w = (read_json(ctx.state / RATE_FILE) or {}).get("wait") or {}
    return proc_matches(w.get("pid"), w.get("pid_start"), ("superh",))


def cmd_rate_wait(ctx, a):
    """Run in the background by the dispatcher (next_action=rate-wait): returns once a
    rate-limited lane may be requeued (its reset time came, or a weekly probe has kept
    working long enough), so the dispatcher is woken to tick again."""
    st = read_json(ctx.state / RATE_FILE) or {}
    if _rate_wait_live(ctx):
        print("STATUS=busy")
        print(f"REASON=已经有一个 rate-wait 在等（pid {st['wait'].get('pid')}）")
        return EXIT_BUSY
    pid = os.getpid()
    st["wait"] = {"pid": pid, "pid_start": proc_start_time(pid), "since": now_iso()}
    _try_write_json(ctx.state / RATE_FILE, st)
    timeout = float(a.timeout)
    interval = max(0.2, float(a.interval))
    t0 = time.time()
    try:
        while True:
            lanes = ctx.all_lanes()
            stages = {k: lane_stage(ctx, l) for k, l in lanes.items()}
            plan = rate_plan(ctx, lanes, stages)
            if plan["retry"] or not plan["limited"]:
                print("STATUS=ok")
                print(f"RATE_RETRY={','.join(plan['retry']) or '-'}")
                return 0
            left = timeout - (time.time() - t0)
            if left <= 0:
                print("STATUS=timeout")
                why = f"最早 {_local_time(plan['next_at'])} 可续跑" if plan["next_at"] else "还在等试跑的那一路"
                if plan["warming"]:
                    why += f"；试跑中：{', '.join(plan['warming'])}"
                print(f"REASON=等了 {int(timeout)} 秒，{why}")
                return 0
            time.sleep(min(interval, left))
    finally:
        cur = read_json(ctx.state / RATE_FILE) or {}
        if (cur.get("wait") or {}).get("pid") == pid:
            cur.pop("wait", None)
            _try_write_json(ctx.state / RATE_FILE, cur)


# ------------------------------------------------------------------ build slots
#
# issue #34: what eats the memory is compiling, not a lane as such. `resources`
# (#22) holds from prepare to merge, so using it for "one compile at a time" would
# serialize whole lanes. `build-slot -- <command>` runs one command under one of
# `build_slots` machine-wide tokens (flock on .git/super-harness/build-slots/);
# writing specs, reviews and codex keep running in parallel. Nested calls (a
# wrapped verification command that itself calls build-slot) pass straight through.

BUILD_SLOT_DIR = "build-slots"


def _build_slot_count(ctx) -> int:
    try:
        return max(0, int(ctx.config.get("build_slots") or 0))
    except (TypeError, ValueError):
        return 0


class BuildSlotTimeout(Exception):
    pass


@contextmanager
def build_slot(ctx, key: str, cmd_text: str = "", on_wait=None):
    """Hold one build slot for the duration of the block. Yields the slot index,
    or None when slots are off / already held by an enclosing build-slot."""
    n = _build_slot_count(ctx)
    if n <= 0 or fcntl is None or os.environ.get("SUPERH_BUILD_SLOT"):
        yield None
        return
    d = ctx.state / BUILD_SLOT_DIR
    d.mkdir(parents=True, exist_ok=True)
    pid = os.getpid()
    me = {"key": key, "pid": pid, "pid_start": proc_start_time(pid), "cmd": cmd_text[:200]}
    wait_path = d / f"wait-{pid}.json"
    try:
        wait_min = float(ctx.config.get("build_slot_wait_min") or 0)
    except (TypeError, ValueError):
        wait_min = 60.0
    deadline = time.time() + wait_min * 60 if wait_min > 0 else None
    held = None
    waited = False
    try:
        while held is None:
            for i in range(n):
                f = open(d / f"slot-{i}.lock", "a+")
                try:
                    fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                except OSError:
                    f.close()
                    continue
                held = (i, f)
                break
            if held is not None:
                break
            if not waited:
                waited = True
                write_json(wait_path, {**me, "since": now_iso()})
                if on_wait:
                    on_wait(build_slot_state(ctx))
            if deadline is not None and time.time() >= deadline:
                raise BuildSlotTimeout(f"等编译令牌超过 {wait_min:g} 分钟（build_slots={n}）")
            time.sleep(1.0)
    finally:
        try:
            wait_path.unlink()
        except OSError:
            pass
    i, f = held
    info = d / f"slot-{i}.json"
    write_json(info, {**me, "slot": i, "since": now_iso()})
    old = os.environ.get("SUPERH_BUILD_SLOT")
    os.environ["SUPERH_BUILD_SLOT"] = str(i)
    try:
        yield i
    finally:
        if old is None:
            os.environ.pop("SUPERH_BUILD_SLOT", None)
        else:
            os.environ["SUPERH_BUILD_SLOT"] = old
        try:
            info.unlink()
        except OSError:
            pass
        try:
            fcntl.flock(f.fileno(), fcntl.LOCK_UN)
        finally:
            f.close()


def build_slot_state(ctx) -> dict:
    n = _build_slot_count(ctx)
    d = ctx.state / BUILD_SLOT_DIR
    holders, waiting = [], []
    if n > 0 and d.is_dir():
        for p in sorted(d.glob("*.json")):
            r = read_json(p) or {}
            if not proc_matches(r.get("pid"), r.get("pid_start"), ("superh",)):
                continue
            (holders if p.name.startswith("slot-") else waiting).append(
                {k: r.get(k) for k in ("key", "pid", "since", "slot", "cmd") if r.get(k) is not None})
    return {"max": n, "holders": holders, "waiting": sorted(waiting, key=lambda x: x.get("since", ""))}


def _lane_of_cwd(ctx) -> str:
    cwd = Path.cwd().resolve()
    for k, l in ctx.all_lanes().items():
        wt = l.get("worktree")
        if not wt:
            continue
        try:
            cwd.relative_to(Path(wt).resolve())
            return k
        except ValueError:
            continue
    return ""


def cmd_build_slot(ctx, a):
    argv = list(a.command or [])
    if argv and argv[0] == "--":
        argv = argv[1:]
    if not argv:
        die("build-slot 需要命令：superh.py build-slot -- <命令>")
    shell = len(argv) == 1 and any(c.isspace() for c in argv[0])
    text = argv[0] if shell else " ".join(shlex.quote(x) for x in argv)
    key = a.key or os.environ.get("SUPERH_KEY") or _lane_of_cwd(ctx) or "-"

    def waiting(state):
        who = ", ".join(f"{h.get('key')}" for h in state["holders"]) or "?"
        print(f"[super-harness] 等编译令牌（build_slots={state['max']}，正在用的：{who}）……", file=sys.stderr, flush=True)

    try:
        with build_slot(ctx, key, text, on_wait=waiting) as slot:
            if slot is not None and os.environ.get("SUPERH_BUILD_SLOT_VERBOSE"):
                print(f"[super-harness] 拿到编译令牌 {slot}", file=sys.stderr, flush=True)
            return _run_forwarding(argv[0] if shell else argv, shell)
    except BuildSlotTimeout as e:
        print(f"[super-harness] {e}；命令没有运行：{text}", file=sys.stderr)
        return 75


def _run_forwarding(cmd, shell: bool) -> int:
    """Run cmd in the foreground, passing SIGTERM / SIGINT / SIGHUP on to it.
    Exit code as a shell would report it (128 + signal when killed)."""
    p = subprocess.Popen(["sh", "-c", cmd] if shell else cmd)
    old = {}

    def fwd(signum, _frame):
        try:
            p.send_signal(signum)
        except OSError:
            pass
    for s in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        try:
            old[s] = signal.signal(s, fwd)
        except (ValueError, OSError):
            pass
    try:
        rc = p.wait()
    finally:
        for s, h in old.items():
            signal.signal(s, h)
    return 128 - rc if rc < 0 else rc


def _ctx_for_build_slot():
    if git(["rev-parse", "--git-common-dir"]).returncode == 0:
        return Ctx()
    for var in ("SUPERH_WORKTREE", "SUPERH_MAIN_ROOT"):
        d = os.environ.get(var)
        if d and Path(d).is_dir():
            here = os.getcwd()
            os.chdir(d)
            try:
                return Ctx()
            finally:
                os.chdir(here)
    die("不在 git 仓库内")


# ------------------------------------------------------------------ keep patches
#
# issue #34: bmad-build-auto's bad_spec loop in B1 reverts the code before it
# re-derives it. A worker kept the first implementation as a patch in /tmp —
# a RAM disk on that machine, gone on reboot, and the only copy once the code
# was reverted. `keep-patch` writes it next to the lane records instead.

# ------------------------------------------------------------------ load flakes
#
# issue #37: a full test run fails, the failing test passes on its own, and the
# worker moves on calling it load jitter. `flaky` keeps what that call rested on
# (test names, the lines of output that failed, the load average, the CPU count)
# in flaky.json; integrate writes the table into the spec before the ff; the
# board lists tests called flaky in two or more lanes so a person decides
# whether to fix the test or record it as a known flake.

FLAKY_FILE = "flaky.json"
FLAKY_TITLE = "负载抖动记录（super-harness）"
FLAKY_REPEAT = 2


def load_flaky(ctx) -> dict:
    d = read_json(ctx.state / FLAKY_FILE)
    if not isinstance(d, dict) or not isinstance(d.get("items"), list):
        d = {"items": [], "known": {}}
    d.setdefault("known", {})
    return d


def _loadavg():
    try:
        return [round(x, 2) for x in os.getloadavg()]
    except (OSError, AttributeError):
        return None


# issue #43: half the load behind the jitter in one epic came from the pipeline
# itself (a Go suite next to a web suite, an image build, a sub-agent's vitest).
# `flaky` notes what the pipeline was running at that moment: processes whose
# cwd is in the main worktree or a lane worktree, minus the shells and claude
# processes around them, heaviest first by CPU time; plus the build-slot holders.
# No /proc (macOS) → None, and the spec column stays empty.

CONCURRENT_MAX = 5
CONCURRENT_MIN_CPU_S = 1.0
_SHELLS = {"sh", "bash", "zsh", "dash", "ksh", "fish", "login", "su", "sudo", "tmux", "screen"}


def _proc_root() -> Path:
    return Path(os.environ.get("SUPERH_PROC_ROOT") or "/proc")


def _skip_proc(argv: list) -> bool:
    if not argv:
        return True
    names = [os.path.basename(a) for a in argv[:2]]
    text = " ".join(argv)
    if "claude" in names or "@anthropic-ai/claude" in text or "claude-code" in text:
        return True
    if "superh.py" in text:
        return True
    if names[0] in _SHELLS:
        # an interactive shell, or a `bash -c` wrapper whose children are listed on
        # their own; `bash dev/up.sh` is real work and stays
        rest = argv[1:]
        return not rest or "-c" in rest[:3] or all(a.startswith("-") for a in rest)
    return False


def _proc_cpu_s(stat: str) -> float:
    try:
        fields = stat[stat.rindex(")") + 2:].split()
        tick = os.sysconf("SC_CLK_TCK") if hasattr(os, "sysconf") else 100
        return (int(fields[11]) + int(fields[12])) / float(tick or 100)
    except (ValueError, IndexError, OSError):
        return 0.0


def _pipeline_roots(ctx) -> list:
    """[(resolved path, label)], longest first so a lane under the main root wins."""
    roots = [(str(ctx.root.resolve()), "main")]
    for k, l in ctx.all_lanes().items():
        wt = l.get("worktree")
        if wt and l.get("phase") not in ("done", "abandoned"):
            roots.append((os.path.realpath(wt), k))
    roots.append((os.path.realpath(ctx.wt_root), "worktree_root"))
    return sorted(roots, key=lambda r: -len(r[0]))


def _where(path: str, roots) -> str:
    for root, label in roots:
        if path == root or path.startswith(root + os.sep):
            if label == "worktree_root":
                rest = path[len(root):].lstrip(os.sep)
                return rest.split(os.sep, 1)[0] or label
            return label
    return ""


def pipeline_processes(ctx):
    """Heaviest commands the pipeline is running now, or None without /proc."""
    proc = _proc_root()
    try:
        pids = [d for d in os.listdir(proc) if d.isdigit()]
    except OSError:
        return None
    if not pids:
        return None
    roots = _pipeline_roots(ctx)
    me = os.getpid()
    agg: dict = {}
    for d in pids:
        if int(d) == me:
            continue
        base = proc / d
        try:
            cwd = os.readlink(base / "cwd")
            raw = (base / "cmdline").read_bytes()
            stat = (base / "stat").read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        if not raw:
            continue  # kernel thread or zombie
        where = _where(cwd, roots)
        if not where:
            continue
        argv = [a.decode("utf-8", "replace") for a in raw.rstrip(b"\0").split(b"\0")]
        if _skip_proc(argv):
            continue
        cmd = " ".join(" ".join(argv).split())  # one line: it goes into a markdown table cell
        if len(cmd) > 160:
            cmd = cmd[:157] + "..."
        e = agg.setdefault((where, cmd), {"where": where, "cmd": cmd, "cpu_s": 0.0, "procs": 0})
        e["cpu_s"] += _proc_cpu_s(stat)
        e["procs"] += 1
    out = sorted((e for e in agg.values() if e["cpu_s"] >= CONCURRENT_MIN_CPU_S), key=lambda e: -e["cpu_s"])
    for e in out:
        e["cpu_s"] = round(e["cpu_s"], 1)
    return out[:CONCURRENT_MAX]


def flaky_concurrent(ctx):
    """What goes into a flaky record's `concurrent`: build-slot holders first, then
    pipeline_processes(). None when neither can be read (no /proc, no holders)."""
    slots = [{"where": h.get("key") or "?", "cmd": " ".join(str(h.get("cmd") or "").split())[:160], "build_slot": h.get("slot")}
             for h in build_slot_state(ctx)["holders"]]
    procs = pipeline_processes(ctx)
    if procs is None:
        return slots or None
    return slots + procs


def _concurrent_text(conc, sep="; ", width=0) -> str:
    if conc is None:
        return ""
    if not conc:
        return "无"
    parts = []
    for c in conc:
        extra = "（编译令牌）" if "build_slot" in c else (f"（CPU {c.get('cpu_s')}s）" if c.get("cpu_s") is not None else "")
        cmd = str(c.get("cmd") or "")
        if width and len(cmd) > width:
            cmd = cmd[:width - 3] + "..."
        parts.append(f"{c.get('where')}: {cmd}{extra}")
    return sep.join(parts)


def flaky_repeats(ctx) -> list:
    """Tests called flaky in FLAKY_REPEAT or more lanes and not recorded as known."""
    d = load_flaky(ctx)
    by: dict = {}
    for it in d["items"]:
        by.setdefault(it.get("test", ""), []).append(it)
    out = []
    for test, its in sorted(by.items()):
        keys = sorted({i.get("key") for i in its})
        if test and len(keys) >= FLAKY_REPEAT and test not in d["known"]:
            out.append({"test": test, "lanes": keys, "count": len(its),
                        "loadavg": [i.get("loadavg") for i in its][-3:]})
    return out


def _flaky_block(items) -> str:
    rows = [f"### {FLAKY_TITLE}", "",
            "全量测试失败、单独重跑通过，按负载抖动处理的用例。判断依据记在这里，事后分得清抖动和真失败。", "",
            "| 时间 | 用例 | load average（1/5/15 分钟） | CPU | 本流水线同时在跑 | 失败输出摘录 |",
            "|---|---|---|---|---|---|"]
    for it in items:
        la = "/".join(str(x) for x in (it.get("loadavg") or [])) or "?"
        ex = " ⏎ ".join(ln.strip() for ln in (it.get("excerpt") or "").splitlines() if ln.strip())[:300]
        conc = _concurrent_text(it.get("concurrent"), width=100).replace("|", "/").replace("`", "'")
        rows.append(f"| {it.get('at', '')[:16]} | `{it.get('test', '')}` | {la} | {it.get('cpus') or '?'} | "
                    f"{conc} | {ex.replace('|', '/') or '（没有给）'} |")
    return "\n".join(rows)


FLAKY_BLOCK_RE = re.compile(r"(?ms)^### " + re.escape(FLAKY_TITLE) + r"\n.*?(?=^#{1,3} |\Z)")


def _with_flaky_block(text: str, items) -> str:
    block = _flaky_block(items)
    if FLAKY_BLOCK_RE.search(text):
        return FLAKY_BLOCK_RE.sub(lambda _m: block + "\n\n", text, count=1).rstrip("\n") + "\n"
    return _with_block(text, block, inside_contract=False)


def _sync_flaky_spec(ctx, lane, wt: Path):
    """Before the ff: the spec carries every flaky call of this story (issue #37)."""
    key = lane["key"]
    items = [i for i in load_flaky(ctx)["items"] if i.get("key") == key]
    if not items:
        return
    rel = _lane_spec(ctx, key, wt)
    if not rel or not (wt / rel).is_file():
        print(f"WARN=这一路记过 {len(items)} 次负载抖动，但没找到 spec，判断依据只在 .git/super-harness/{FLAKY_FILE} 里")
        return
    text = (wt / rel).read_text(encoding="utf-8")
    new = _with_flaky_block(text, items)
    if new == text:
        return
    write_atomic(wt / rel, new)
    r = git(["add", "--", rel], cwd=wt)
    if r.returncode == 0:
        r = git(["commit", "-q", "-m", f"docs({key}): record tests treated as load flakes"], cwd=wt)
    if r.returncode != 0:
        git(["reset", "-q", "--", rel], cwd=wt)
        git(["checkout", "-q", "--", rel], cwd=wt)
        print(f"WARN=没能把负载抖动记录写进 {rel}（{(r.stderr or r.stdout).strip()[-200:]}）")
        return
    print(f"FLAKY_RECORDED={len(items)} {rel}")


def cmd_flaky(ctx, a):
    if a.known:
        with _guard(ctx, ".flaky.guard"):
            d = load_flaky(ctx)
            d["known"][a.known] = {"note": a.note or "", "at": now_iso()}
            write_json(ctx.state / FLAKY_FILE, d)
        print("STATUS=ok")
        print(f"KNOWN={a.known}")
        return 0
    if a.list or not a.test:
        if not a.list:
            die("要记录负载抖动时至少给一个 --test <用例名>；说不出是哪个用例失败的，不能按抖动处理",
                "HINT=重跑一次全量测试拿到失败用例名；还是拿不到就按失败处理")
        d = load_flaky(ctx)
        if a.json:
            print(json.dumps({"items": d["items"], "known": d["known"], "repeats": flaky_repeats(ctx)},
                             ensure_ascii=False, indent=2))
            return 0
        for it in d["items"]:
            la = "/".join(str(x) for x in (it.get("loadavg") or [])) or "?"
            conc = _concurrent_text(it.get("concurrent"))
            print(f"{it.get('at', '')[:16]}  {it.get('key')}  {it.get('test')}  load {la}  cpu {it.get('cpus') or '?'}"
                  + (f"  同时在跑：{conc}" if conc else ""))
        for test, k in sorted(d["known"].items()):
            print(f"已知抖动：{test}  {k.get('note', '')}")
        return 0
    key = a.key or os.environ.get("SUPERH_KEY") or _lane_of_cwd(ctx)
    if not key:
        die("不知道是哪条 story：在 lane worktree 里运行，或者写明 story key（flaky <KEY> --test ...）")
    excerpt = a.excerpt or ""
    if a.excerpt_file:
        try:
            excerpt = Path(a.excerpt_file).read_text(encoding="utf-8", errors="replace")
        except OSError as e:
            excerpt = f"(读 {a.excerpt_file} 失败：{e})"
    lines = [ln for ln in excerpt.splitlines() if ln.strip()]
    if not lines and (a.excerpt_file or a.excerpt) and not a.no_excerpt:
        # issue #61: a grep that matched nothing left a 0-byte file, and the record had
        # no evidence; the caller still has the log now, the retro won't
        die(f"失败输出摘录是空的（{'--excerpt-file ' + a.excerpt_file if a.excerpt_file else '--excerpt'}），没有记账",
            "HINT=从测试日志里重新摘出失败那几行再跑一次本命令；日志确实没留下来，就去掉 --excerpt / --excerpt-file，"
            "加 --no-excerpt \"<为什么没有>\"")
    excerpt = "\n".join(lines[-20:])[-2000:]
    if not lines:
        excerpt = f"（没有摘录：{a.no_excerpt.strip()}）" if a.no_excerpt.strip() else ""
    load = _loadavg()
    if a.load:
        try:
            load = [float(x) for x in re.split(r"[\s,/]+", a.load.strip()) if x][:3]
        except ValueError:
            die(f"--load 写法不对：{a.load!r}（写成 9.8 或 9.8/7.1/5.0）")
    lane = ctx.lane(key) or {}
    tests = [t.strip() for t in a.test if t.strip()]
    conc = flaky_concurrent(ctx)
    with _guard(ctx, ".flaky.guard"):
        d = load_flaky(ctx)
        for tname in tests:
            d["items"].append({"key": key, "test": tname, "at": now_iso(), "loadavg": load, "cpus": os.cpu_count(),
                               "excerpt": excerpt, "command": a.command or "", "attempt": lane.get("attempts"),
                               "concurrent": conc})
        write_json(ctx.state / FLAKY_FILE, d)
    print("STATUS=ok")
    print(f"KEY={key}")
    if not excerpt:
        print("WARN=没有给失败输出摘录，事后只能回日志里找原因；用 --excerpt-file 重新记一次更好")
    for tname in tests:
        print(f"FLAKY={tname}")
    print(f"LOADAVG={'/'.join(str(x) for x in (load or [])) or '?'}")
    print(f"CPUS={os.cpu_count() or '?'}")
    if conc is None:
        print("CONCURRENT=unavailable（读不到 /proc，没有记录）")
    elif not conc:
        print("CONCURRENT=none")
    for c in conc or []:
        print(f"CONCURRENT={_concurrent_text([c])}")
    known = [tname for tname in tests if tname in d["known"]]
    for tname in known:
        print(f"KNOWN={tname}")
    rep = [r for r in flaky_repeats(ctx) if r["test"] in tests]
    for r in rep:
        print(f"REPEATED={r['test']} 在 {len(r['lanes'])} 路里被判为抖动：{', '.join(r['lanes'])}")
    print("NEXT=在 spec 的验证记录（## Auto Run Result 或 Verification）里写一行：哪些用例按负载抖动处理、"
          "依据是单独重跑通过、load average 多少；CONCURRENT= 列出了流水线自己的命令时也写上")
    return 0


def keep_patches(ctx, key) -> list:
    def n_of(p):
        m = re.search(r"\.keep-(\d+)\.patch$", p.name)
        return int(m.group(1)) if m else 0
    return sorted(ctx.lanes.glob(f"{glob.escape(key)}.keep-*.patch"), key=n_of) if ctx.lanes.is_dir() else []


def cmd_keep_patch(ctx, a):
    key = a.key
    wt = Path.cwd()
    top = git(["rev-parse", "--show-toplevel"], cwd=wt).stdout.strip()
    if not top:
        die("不在 git worktree 里")
    wt = Path(top)
    base = a.base or git(["rev-parse", "--verify", "--quiet", f"refs/tags/harness/{key}/start^{{commit}}"],
                         cwd=wt).stdout.strip() or (ctx.lane(key) or {}).get("base", "")
    if not base:
        die(f"找不到 {key} 的起点（harness/{key}/start tag 不在，也没传 --base）")
    # diff the whole tree (untracked files too) without touching the real index
    idx = git(["rev-parse", "--git-path", "index"], cwd=wt).stdout.strip()
    idx_path = Path(idx) if os.path.isabs(idx) else wt / idx
    fd, tmp_idx = tempfile.mkstemp(prefix="superh-keep-index-")
    os.close(fd)
    try:
        if idx_path.exists():
            shutil.copyfile(idx_path, tmp_idx)
        env = dict(os.environ, GIT_INDEX_FILE=tmp_idx)
        git(["add", "-A"], cwd=wt, env=env)
        excl = [f":(exclude){ctx.artifacts_rel().rstrip('/')}/spec-*"]
        if _bmad().is_v7(wt):
            excl = [f":(exclude){_bmad().record_path(wt, key) or excl[0]}"]
        r = git(["diff", "--cached", "--binary", base, "--", ".", *excl], cwd=wt, env=env, raw=True)
        names = git(["diff", "--cached", "--name-only", base, "--", ".", *excl], cwd=wt, env=env).stdout.split()
    finally:
        try:
            os.unlink(tmp_idx)
        except OSError:
            pass
    if r.returncode != 0:
        die(f"git diff 失败：{r.stderr.strip()[:300]}")
    if not r.stdout.strip():
        print("STATUS=skip")
        print(f"REASON=工作树和 {base[:12]} 之间除了 spec 没有改动，不用存")
        return 0
    prev = keep_patches(ctx, key)
    m = re.search(r"\.keep-(\d+)\.patch$", prev[-1].name) if prev else None
    n = int(m.group(1)) + 1 if m else 1
    path = ctx.lanes / f"{key}.keep-{n}.patch"
    write_atomic(path, r.stdout)
    print("STATUS=ok")
    print(f"KEEP_PATCH={path}")
    print(f"BASE={base}")
    print(f"FILES={len(names)}")
    return 0


def _keep_patch_pending(ctx, key, wt: Path) -> list:
    """Keep patches whose changes are not in the worktree (git apply --check passes)."""
    out = []
    for p in keep_patches(ctx, key)[-1:]:
        r = git(["apply", "--check", str(p)], cwd=wt)
        if r.returncode == 0:
            out.append(p)
    return out


# ------------------------------------------------------------------ spec backup
#
# issue #31: a worker's spec was cut to 0 bytes when the disk filled up. The spec
# is written by the agent's edit tool, out of the plugin's reach, so launch and
# retry keep a copy; before a new attempt, a 0-byte or much shorter spec is put
# back from it (the short one is kept next to the backup).

def _spec_backup_path(ctx, key) -> Path:
    return ctx.lanes / f"{key}.spec-backup.md"


def _spec_guard(ctx, lane, restore: bool) -> list:
    """Back the lane's spec up, or (restore=True) put a truncated one back.
    Returns output lines. Updates lane in memory; the caller saves it."""
    key = lane["key"]
    wt = Path(lane.get("worktree") or "")
    if not wt.is_dir():
        return []
    rel = _lane_spec(ctx, key, wt)
    if not rel:
        return []
    cur = wt / rel
    try:
        size = cur.stat().st_size
    except OSError:
        return []
    bk = _spec_backup_path(ctx, key)
    meta = lane.get("spec_backup") or {}
    bsize = None
    if meta.get("rel") == rel:
        try:
            bsize = bk.stat().st_size
        except OSError:
            bsize = None
    short = bool(bsize) and (size == 0 or (bsize >= SPEC_SHRINK_MIN and size < bsize * SPEC_SHRINK_RATIO))
    if short and not restore:
        return [f"WARN=spec {rel} 只剩 {size} 字节（上次备份 {bsize} 字节），可能是磁盘写满时被截断；"
                f"下次 retry 或 launch 前会从备份恢复"]
    if short:
        aside = ctx.lanes / f"{key}.spec-short-{time.strftime('%Y%m%d-%H%M%S')}.md"
        try:
            write_atomic(aside, cur.read_bytes())
            write_atomic(cur, bk.read_bytes())
        except OSError as e:
            return [f"WARN=spec {rel} 只剩 {size} 字节，从备份恢复失败：{e}"]
        lane["spec_restored"] = {"rel": rel, "at": now_iso(), "size": size, "backup_size": bsize,
                                 "short_copy": str(aside)}
        lane.setdefault("notes", []).append(f"spec restored from backup ({size} -> {bsize} bytes)")
        return [f"SPEC_RESTORED={rel}（{size} 字节 → 备份的 {bsize} 字节；原来的短版本存到 {aside}）"]
    if size == 0:
        return [f"WARN=spec {rel} 是 0 字节，没有可用的备份"]
    try:
        write_atomic(bk, cur.read_bytes())
    except OSError as e:
        return [f"WARN=spec 备份没写成（{e}），沿用上一份备份"]
    lane["spec_backup"] = {"rel": rel, "size": size, "at": now_iso()}
    return []


# ----------------------------------------------------------------------- analysis

def lane_stage(ctx, lane) -> tuple[str, str]:
    """Derived stage of a lane — first matching rule wins (cf. superagent 003 stage table)."""
    key = lane["key"]
    phase = lane.get("phase")
    if phase in ("done", "abandoned"):
        return phase, ""
    op = lane.get("op")
    if op and op_live(op):
        if op.get("name") == "prepare":
            return "preparing", f"prepare 进行中（pid {op.get('pid')}，{op.get('started_at', '')} 起）"
        if op.get("name") == "launch":
            return "preparing", f"launch 正在检查环境（pid {op.get('pid')}，{op.get('started_at', '')} 起）"
        return "integrating", f"合流进行中（pid {op.get('pid')}，{op.get('started_at', '')} 起）"
    if phase == "conflict":
        wt = Path(lane.get("worktree", ""))
        if wt.is_dir() and not _conflicted(wt):
            # resolved by hand (with or without `rebase --continue`): integrate resumes it
            return "ready", "冲突已解决，待继续合流"
        files = ", ".join(lane.get("conflict_files", [])[:6])
        hist = lane.get("conflicts") or []
        extra = ""
        if hist:
            last = hist[-1]
            extra = f"（第 {len(hist)} 次"
            if last.get("with"):
                extra += f"，和 {', '.join(last['with'][:4])} 冲突"
            extra += "；需要人处理）" if last.get("merge_fix") == "person" else "）"
        return "conflict", f"合流冲突{extra}：{files}"
    if phase == "held":
        return "held", lane.get("hold_reason", "")
    if phase in ("integrating", "merged"):
        return "integrating", "合流中" if phase == "integrating" else "已合入 sprint 分支，待 build-sync"
    if phase == "preparing":
        return "queued", "prepare 中断，待重做（prepare 会先清理现场）"
    proc = read_json(ctx.lane_path(key, "proc"))
    if phase == "prepared" or not proc or proc.get("attempt") != lane.get("attempts"):
        return "queued", "等待启动 worker"
    res = read_json(ctx.lane_path(key, "result"))
    if proc.get("exit_code") is None:
        model = f"，模型 {proc['model']}" if proc.get("model") else ""
        if proc_matches(proc.get("pid"), proc.get("pid_start"), ("superh",)):
            return "working", f"worker 运行中（第 {proc.get('attempt')} 次{model}）{_slot_note(ctx, key)}"
        if _worker_child_alive(ctx, proc):
            # the launcher died but claude is still working in the worktree:
            # reporting `crashed` here would get a second worker started next to it
            return "working", (f"worker 运行中（第 {proc.get('attempt')} 次{model}；launch 进程已退出，"
                               f"claude 进程 {proc.get('child_pid')} 仍在运行）{_slot_note(ctx, key)}")
        if not res or res.get("attempt") != proc.get("attempt"):
            rl = _rate_limit_of(ctx, lane, proc)
            if rl:
                return "rate_limited", rate_limit_detail(rl)
            ev = _disk_evidence(ctx, proc, None, logs=True)
            if ev:
                return "disk_full", f"worker 进程已消失但没有落盘退出码，像是磁盘写满：{ev}"
            ev = _reclaim_evidence(ctx, proc)
            if ev:
                return "reclaimed", f"worker 进程已消失、没有回报，像是内存吃紧时被宿主回收（{ev}），可续跑"
            return "crashed", "worker 进程已消失但没有落盘退出码（宿主会话结束或被杀）"
        # the worker reported before it went away: its report stands
    if not res or res.get("attempt") != proc.get("attempt"):
        rl = _rate_limit_of(ctx, lane, proc)
        if rl:
            return "rate_limited", rate_limit_detail(rl)
        ev = _disk_evidence(ctx, proc, None, logs=True)
        if ev:
            return "disk_full", f"worker 退出（exit={proc.get('exit_code')}）但没有回报，像是磁盘写满：{ev}"
        ev = _reclaim_evidence(ctx, proc)
        if ev:
            return "reclaimed", f"worker 被结束（exit={proc.get('exit_code')}）、没有回报，像是内存吃紧时被回收（{ev}），可续跑"
        tail = (proc.get("result_text") or "").strip().splitlines()[-1:] or [""]
        bg = proc.get("bg_launches") or {}
        mid = _mid_spec_exit(proc)
        if mid and not bg:
            return "failed", (f"{mid}（exit={proc.get('exit_code')}，没有回报）。spec 已存在，retry 会按 harness-state "
                              f"续作，不用 --reset：{tail[0][:120]}")
        if bg:
            what = "、".join(w for k, w in (("agent", "子 agent"), ("bash", "命令")) if bg.get(k))
            return "failed", (f"worker 启动了后台{what}，没有回报就结束了本轮，claude -p 退出时后台任务被一起结束"
                              f"（exit={proc.get('exit_code')}）。worktree 里可能留有没提交的半成品，"
                              f"retry 会检查：{tail[0][:120]}")
        return "failed", f"worker 退出（exit={proc.get('exit_code')}）但没有回报：{tail[0][:160]}"
    st = res.get("status")
    if st == "ready":
        return "ready", res.get("summary", "")
    if st == "disk_full":
        return "disk_full", res.get("summary", "") or "worker 回报磁盘写满"
    if st in ("blocked", "failed"):
        ev = _disk_evidence(ctx, proc, res, logs=False)
        if ev:
            return "disk_full", f"worker 回报 {st}，像是磁盘写满（{ev}）：{res.get('summary', '')}"
    if st in ("blocked", "failed", "quota"):
        return st, res.get("summary", "")
    return "failed", f"未知回报状态 {st!r}"


def _slot_note(ctx, key) -> str:
    if _build_slot_count(ctx) <= 0:
        return ""
    st = build_slot_state(ctx)
    for w in st["waiting"]:
        if w.get("key") == key:
            mins = int(_iso_age(w.get("since")) // 60)
            return f"，等编译令牌 {mins} 分钟"
    if any(h.get("key") == key for h in st["holders"]):
        return "，正在编译（占着编译令牌）"
    return ""


def _worker_child_alive(ctx, proc) -> bool:
    hints = ("claude", Path(str(ctx.config.get("claude_bin") or "claude")).name)
    return proc_matches(proc.get("child_pid"), proc.get("child_start"), hints)


SH_CMD = "python3 .claude/harness/scripts/superh.py"
_REINTEGRATE = "，然后回主 worktree 跑 " + SH_CMD + " integrate {key}"
HOLD_HINTS = {
    "verify": ("cd {wt}，修好 verify_command 报的问题并 commit" + _REINTEGRATE + "。没人值守时让 worker 修：" + SH_CMD +
               " resume {key} --note \"<要点>\"，它会带着失败输出重新启动，修完照常合流（每路最多 "
               + str(MAX_REPAIRS) + " 次）"),
    "build-verify": ("cd {wt} && python3 .claude/harness/scripts/harness-commit.py build-verify {key}，"
                     "按输出修好并 commit" + _REINTEGRATE + "；也可以 " + SH_CMD + " resume {key} --note \"<要点>\" 让 worker 修"),
    "lane-dirty": "cd {wt} && git status，把多出来的文件提交、删掉或加进 .gitignore" + _REINTEGRATE,
    "rebase": ("cd {wt} && git status，rebase 卡住了：手工处理（解决后 git add，"
               "再 GIT_EDITOR=true git rebase --continue）" + _REINTEGRATE),
    "branch-missing": "lane 分支已不存在；确认这一路不要了就 " + SH_CMD + " abandon {key} --yes，story 会重新排队",
    "worktree-missing": "lane worktree 已不存在；确认这一路不要了就 " + SH_CMD + " abandon {key} --yes，story 会重新排队",
    "interrupted": ("integrate 运行中被打断了多次（会话结束或命令被杀）。确认 verify_command 能在 "
                    "verify_timeout_sec 内跑完" + _REINTEGRATE + "，会从断点继续"),
    "ledger": ("cd {wt}，打开 hold_reason 里的 deferred-work.md，对照 lane 原来的版本把列出的 FU 的状态和历史行"
               "挪回各自名下并 commit" + _REINTEGRATE + "（lane 有了新提交就不再比对）"),
    "ff": "ff 合并失败，按 hold_reason 处理" + _REINTEGRATE,
    "sequence": ("合流前顺延递增编号没成功（issue #35），lane 已退回顺延之前。cd {wt}，按 hold_reason 手工改号"
                 "（或修好 sequence_renumber_command）并 commit" + _REINTEGRATE),
    "submodule": ("子模块自动合并之后 submodule_check_command 没通过（issue #36）。cd {wt}，按 hold_reason "
                  "修好子模块指针或兼容清单并 commit" + _REINTEGRATE),
    "disk": ("合流验证连续几次因为磁盘写满失败，先腾出空间（" + SH_CMD + " disk 看余量）" + _REINTEGRATE),
    "rebase_check": ("rebase 时内容变了的提交没通过 rebase_commit_check_command（issue #45），hold_reason 里有提交号。"
                     "cd {wt}，用 git rebase -i 把修补并进那个提交（改完 integrate 会重新比对、重新检查）" + _REINTEGRATE
                     + "；不改、接受这个中间提交就跑 " + SH_CMD + " integrate {key} --accept-rebase-check"),
    "hook": ("integrate_hook_command 没有成功（issue #45），lane 已退回执行前。按 hold_reason 修好命令或 lane 里的内容"
             "并 commit" + _REINTEGRATE),
    "retry-limit": "合流连续重试仍不成功，按 hold_reason 核对 sprint 分支和 lane 分支" + _REINTEGRATE,
    "git-error": "合流时 git 命令出错，按 hold_reason 处理" + _REINTEGRATE,
    "error": "合流时脚本出错，按 hold_reason 处理" + _REINTEGRATE,
    "env": ("worker 启动前环境没就绪（env_check_command / env_up_command），按 hold_reason 把环境起好，"
            "然后执行 " + SH_CMD + " retry {key}"),
    "resource": ("worker 启动前 resource_acquire 失败，按 hold_reason 把资源准备好，然后执行 " + SH_CMD + " retry {key}"),
    "verify-env": ("合流验证前环境没就绪（env_check_command / env_up_command），按 hold_reason 把环境起好"
                   + _REINTEGRATE),
    "prepare": ("prepare 没完成，按 hold_reason 修好原因后执行 " + SH_CMD +
                " abandon {key} --yes（会删这一路的 worktree 和分支），再重新执行 /super-harness:run"),
    "foreign": ("分支或目录不是这次 prepare 建的，super-harness 不会删它；确认无用后手工删掉，再执行 " + SH_CMD +
                " abandon {key} --yes（只改记录，不动分支和目录）"),
}


def resume_hint(ctx, lane) -> str:
    proc = read_json(ctx.lane_path(lane["key"], "proc")) or {}
    sid = proc.get("session_id")
    wt = lane.get("worktree", "")
    if lane.get("phase") == "held" and lane.get("hold_kind") in HOLD_HINTS:
        return HOLD_HINTS[lane["hold_kind"]].format(wt=wt, key=lane["key"])
    if lane.get("phase") not in ("held", "conflict", "done", "abandoned") and lane_stage(ctx, lane)[0] == "disk_full":
        n = int(lane.get("disk_retries") or 0)
        auto = (f"余量回到阈值以上后调度者会自动 retry（还剩 {MAX_DISK_RETRIES - n} 次）"
                if n < MAX_DISK_RETRIES else f"已自动重试 {n} 次")
        return (f"腾出磁盘空间（{SH_CMD} disk 看余量），{auto}；手工重排：{SH_CMD} retry {lane['key']}，"
                f"或 {SH_CMD} retry --disk-full 一次重排所有磁盘写满的 lane")
    if lane.get("phase") not in ("held", "conflict", "done", "abandoned") and lane_stage(ctx, lane)[0] == "reclaimed":
        n = int(lane.get("mem_retries") or 0)
        auto = (f"内存回到阈值以上后调度者会自动续跑，几路一起被回收时一次只重排一路（还剩 {MAX_MEM_RETRIES - n} 次）"
                if n < MAX_MEM_RETRIES else f"已自动重排 {n} 次")
        return f"{auto}；先停掉不用的容器腾出内存（{SH_CMD} mem 看余量）；手工重排：{SH_CMD} retry {lane['key']}"
    st = lane_stage(ctx, lane)[0] if lane.get("phase") not in ("held", "conflict", "done", "abandoned") else ""
    if st == "rate_limited":
        rl = _rate_limit_of(ctx, lane, proc) or {}
        how = ("到点后调度者先只续跑一路试试，没再撞上限再放开其余的" if rl.get("kind") == "weekly"
               else "到点后调度者会自动续跑")
        return f"{_local_time(rl.get('until'))} 之后可续跑，{how}；手工重排：{SH_CMD} retry {lane['key']}"
    if st == "blocked" and _gate_blocked(ctx, lane["key"]):
        return (f"Finalize 提交被 retro_gate 拦下（改动还在 worktree 里）：先在主 worktree 按 pipeline.md §0.A.0 兑现 "
                f"retro 项，再 {SH_CMD} regate {lane['key']}（rebase 到 sprint 分支、放回改动、挪 start tag，重新排队）")
    if sid:
        return f"cd {wt} && claude --resume {sid}"
    return f"cd {wt} && claude"


def analyze(ctx):
    stories, epics = parse_sprint(ctx.sprint_file())
    terminal = set(ctx.terminal())
    parked = set(ctx.parked())
    settled = terminal | parked     # not holding back the epic barrier / serial order / retro
    status = {s["key"]: s["status"] for s in stories}
    tags = harness_tags(ctx)
    lanes = ctx.all_lanes()
    cfg = ctx.config
    overrides = cfg.get("deps_overrides") or {}
    scope = ctx.scope()

    active_lane = {k for k, l in lanes.items() if l.get("phase") not in ("done", "abandoned")}
    inflight = set(active_lane)
    for k, t in tags.items():
        if "start" in t and "done" not in t and status.get(k) not in terminal:
            inflight.add(k)
    # blocked_policy=continue: a lane waiting for a person no longer holds back the
    # implicit orders (serial, epic barrier, retro barrier). Explicit deps still wait.
    stuck = set()
    if cfg.get("blocked_policy") == "continue":
        stuck = {k for k in active_lane if lane_stage(ctx, lanes[k])[0] in STUCK_STAGES}

    def _order_ok(t):
        return t["status"] in settled or t["key"] in stuck

    holders = resource_holders(ctx, lanes)

    rows = []
    for idx, s in enumerate(stories):
        k, st = s["key"], s["status"]
        e = epic_of(k)
        row = {"key": k, "epic": e, "status": st, "deps": overrides.get(k, s["deps"]), "reasons": [],
               "external": []}
        if st in terminal:
            row["state"] = "done"
        elif k in inflight:
            row["state"] = "inflight"
            if k not in active_lane:
                row["reasons"].append("有 harness/<KEY>/start tag 但没有 lane（用 run-inline 跑过、未完成；用 /super-harness:run-inline --continue 收尾）")
        elif st in parked:
            row["state"] = "parked"
            row["reasons"].append(f"status={st}，挂起（parked_statuses），不派发，也不挡 epic 屏障和 retro")
        elif st != "backlog":
            row["state"] = "waiting"
            row["reasons"].append(f"status={st}，不是 backlog，super-harness 不接手")
        else:
            reasons = row["reasons"]
            if e is not None and cfg.get("epic_barrier", True):
                pend = sorted({epic_of(t["key"]) for t in stories
                               if epic_of(t["key"]) is not None and epic_of(t["key"]) < e
                               and not _order_ok(t)})
                for pe in pend:
                    reasons.append(f"epic {pe} 还有未完成的 story")
                if cfg.get("retro_barrier"):
                    # an epic whose only unfinished stories are stuck cannot have its
                    # retro yet; with blocked_policy=continue it doesn't hold the next epic
                    stuck_epics = {epic_of(k) for k in stuck if status.get(k) not in settled}
                    for pe in sorted({epic_of(t["key"]) for t in stories
                                      if epic_of(t["key"]) is not None and epic_of(t["key"]) < e}):
                        rs = epics.get(f"epic-{pe}-retrospective")
                        if rs is not None and rs != "done" and pe not in pend and pe not in stuck_epics:
                            reasons.append(f"epic {pe} 的 retro 还没 done")
            for g in s.get("gates") or []:
                row["external"].append(g)
                reasons.append(_bmad().gate_text(g) or g)
            deps = row["deps"]
            if deps is None:
                if cfg.get("no_deps_policy") == "serial":
                    earlier = [t["key"] for t in stories[:idx] if not _order_ok(t)]
                    if earlier:
                        reasons.append(f"未声明 depends_on，按串行等待 {earlier[0]}")
            else:
                if isinstance(deps, str):
                    deps = [deps]
                for d in deps:
                    if _is_external_dep(d):
                        row["external"].append(str(d))
                        reasons.append(f"等待外部条件 {d}（满足后从依赖里删掉这一项）")
                        continue
                    ks = resolve_dep(str(d), stories)
                    if not ks:
                        reasons.append(f"depends_on 无法解析：{d}")
                    for dk in ks:
                        if dk != k and status.get(dk) not in terminal:
                            reasons.append(f"等待依赖 {dk}")
            for res in sorted(story_resources(cfg, k)):
                if holders.get(res) not in (None, k):
                    reasons.append(f"等待资源 {res}（{holders[res]} 正在用）")
            row["state"] = "waiting" if reasons else "ready"
            if scope is not None and e not in scope:
                # issue #38: outside this run's epics — never launched, not pending
                row["state"] = "out_of_scope"
                reasons.insert(0, f"不在本次运行的范围内（epic {scope_text(scope)}）")
        rows.append(row)

    retro_due = []
    for e in sorted({r["epic"] for r in rows if r["epic"] is not None and (scope is None or r["epic"] in scope)}):
        es = [r for r in rows if r["epic"] == e]
        # parked stories don't hold the retro back, but an epic with nothing
        # delivered (all parked / dropped) has nothing to look back on
        if all(r["state"] in ("done", "parked") for r in es) and any(r["status"] == "done" for r in es):
            rs = epics.get(f"epic-{e}-retrospective")
            if rs is not None and rs != "done":
                retro_due.append(e)
    return rows, lanes, retro_due, epics


# ---------------------------------------------------------------------- commands

def cmd_env(ctx, _a):
    print(json.dumps({
        "main_root": str(ctx.root), "state_dir": str(ctx.state), "worktree_root": str(ctx.wt_root),
        "sprint_branch": ctx.sprint_branch(), "config_file": str(ctx.config_path), "config": ctx.config,
    }, ensure_ascii=False, indent=2))
    return 0


def cmd_plan(ctx, a):
    rows, lanes, retro_due, _ = analyze(ctx)
    if a.json:
        print(json.dumps({"stories": rows, "retro_due": retro_due}, ensure_ascii=False, indent=2))
        return 0
    label = {"done": "完成", "inflight": "在飞", "ready": "就绪", "waiting": "等待", "parked": "挂起",
             "out_of_scope": "范围外"}
    print(f"策略：max_slots={ctx.config['max_slots']} no_deps_policy={ctx.config['no_deps_policy']} "
          f"epic_barrier={ctx.config.get('epic_barrier', True)} retro_barrier={ctx.config['retro_barrier']} "
          f"blocked_policy={ctx.config.get('blocked_policy')}"
          + (f" 范围=epic {scope_text(ctx.scope())}" if ctx.scope() else ""))
    for r in rows:
        if r["state"] == "done":
            continue
        deps = "-" if r["deps"] is None else (",".join(map(str, r["deps"])) or "[]")
        why = "；".join(r["reasons"])
        print(f"  {label[r['state']]:<3} {r['key']:<40} deps={deps}  {why}")
    if retro_due:
        print(f"  待跑 retro 的 epic：{', '.join(map(str, retro_due))}")
    return 0


def main_status(ctx):
    r = git(["status", "--porcelain", "-uall"], cwd=ctx.root)
    head = git(["symbolic-ref", "--short", "HEAD"], cwd=ctx.root).stdout.strip()
    return head, [ln for ln in r.stdout.splitlines() if ln.strip()]


def cmd_tick(ctx, _a):
    rows, lanes, retro_due, _ = analyze(ctx)
    sb = ctx.sprint_branch()
    head, dirty = main_status(ctx)
    stages = {k: lane_stage(ctx, l) for k, l in lanes.items()}
    running = [k for k, (s, _) in stages.items() if s == "working"]
    # a prepare / integrate process that is still alive (started in the background
    # by this or an earlier call) is never handed out again
    live_prepare = sorted(k for k, (s, _) in stages.items() if s == "preparing")
    live_integrate = sorted(k for k, l in lanes.items()
                            if (l.get("op") or {}).get("name") == "integrate" and op_live(l["op"]))
    reprepare = sorted(k for k, l in lanes.items() if l.get("phase") == "preparing" and k not in live_prepare)
    queued = [k for k, (s, _) in stages.items() if s == "queued" and k not in reprepare]
    # issue #38: a lane prepared by an earlier run for a story outside this run's
    # epics is not started (lanes already working are left to finish and merge)
    scope = ctx.scope()
    if scope is not None:
        reprepare = [k for k in reprepare if epic_of(k) in scope]
        queued = [k for k in queued if epic_of(k) in scope]
    # phase=integrating without a live integrate = the dispatcher stopped mid-merge;
    # route it back to integrate (the command is resumable) instead of losing it.
    integrate = sorted(
        [k for k, (s, _) in stages.items() if k not in live_integrate and k not in live_prepare
         and (s == "ready" or lanes[k].get("phase") == "integrating")],
        key=lambda k: (read_json(ctx.lane_path(k, "result")) or {}).get("reported_at", ""))
    orphaned = []
    for k in running:
        proc = read_json(ctx.lane_path(k, "proc")) or {}
        if proc.get("exit_code") is None and (_unfollowed(proc) or not proc_matches(
                proc.get("pid"), proc.get("pid_start"), ("superh",))):
            w = read_json(ctx.lane_path(k, "watch")) or {}
            if not (w.get("attempt") == proc.get("attempt") and proc_matches(w.get("pid"), w.get("pid_start"), ("superh",))):
                orphaned.append(k)
    for k in live_integrate:
        op = lanes[k]["op"]
        w = read_json(ctx.lane_path(k, "watch")) or {}
        if _unfollowed(op) and not (w.get("op_pid") == op.get("pid")
                                    and proc_matches(w.get("pid"), w.get("pid_start"), ("superh",))):
            orphaned.append(k)
    merged = [k for k, l in lanes.items() if l.get("phase") == "merged"]
    attention = []
    for k, (s, d) in stages.items():
        if s in PERSON_STAGES:
            attention.append({"key": k, "stage": s, "detail": d, "worktree": lanes[k].get("worktree"),
                              "takeover": resume_hint(ctx, lanes[k])})
    # issue #40/#41: submodule steps after the ff that failed (update / mainline / push)
    sub_warn = _submodule_warnings(ctx, lanes)
    for w in sub_warn:
        attention.append({"key": w["key"], "stage": "submodule-warn", "detail": w["text"],
                          "worktree": str(ctx.root / (w["path"] or "")),
                          "takeover": f"{SH_CMD} submodule-update" if w["kind"] == "update"
                          else f"修好原因后执行 {SH_CMD} submodule-advance --path {w['path']}"})
    quota_hold = any(a["stage"] == "quota" for a in attention)
    # issue #31: below disk_min_free_gb no new lane starts and no integrate runs
    # (verify_command compiles); lanes already working are left alone.
    disk = disk_state(ctx, update=True)
    disk_low = not disk["ok"]
    deferred_integrate = integrate if disk_low else []
    if disk_low:
        integrate = []
    disk_full = sorted(k for k, (s, _) in stages.items() if s == "disk_full")
    disk_retry = [] if disk_low else [k for k in disk_full
                                      if int(lanes[k].get("disk_retries") or 0) < MAX_DISK_RETRIES]
    cleanup_cmd = str(ctx.config.get("disk_cleanup_command") or "").strip()
    cleanup_due = bool(disk_low and cleanup_cmd and not (read_json(ctx.state / DISK_FILE) or {}).get("cleanup_ran"))
    # issue #34: below mem_min_available_gb no new lane starts; lanes reclaimed for
    # memory go before new stories, one at a time
    mplan = mem_retry_plan(ctx, lanes, stages)
    mem = mplan["mem"]
    mem_low = not mem["ok"]
    mem_hold = mem_low or bool(mplan["auto"])
    busy = len(running) + len(queued) + len(reprepare) + len(live_prepare)
    free = max(0, ctx.config["max_slots"] - busy)
    ready = [r["key"] for r in rows if r["state"] == "ready"]
    # issue #63: a release story held for the codex catch-up doesn't take a slot from others
    skipped = codex_skipped(ctx, rows)
    cgate = codex_story_gate(ctx, skipped, reprepare + ready + queued)
    held_release = set(cgate["stories"]) if cgate and cgate["mode"] == "block" else set()
    ready = [k for k in ready if k not in held_release]
    # two ready stories that declare the same resource never start together
    taken = set().union(*(story_resources(ctx.config, k) for k in reprepare)) if reprepare else set()
    picked = []
    for k in ready:
        if len(picked) >= free:
            break
        rs = story_resources(ctx.config, k)
        if rs & taken:
            continue
        picked.append(k)
        taken |= rs
    # post_epic_command must not run under a working lane: no new workers until it ran
    post_epic = [] if not str(ctx.config.get("post_epic_command") or "").strip() else _post_epic_state(ctx)["pending"]
    # issue #45: lanes stopped by an API rate limit; several weekly hits together stop new lanes
    rplan = rate_plan(ctx, lanes, stages)
    rate_hold = rplan["hold"]
    # issue #39: retro_gate=block is checked before every launch, not only when an epic starts
    gate = retro_gate_plan(ctx, lanes, stages, reprepare + picked, queued)
    gate_out = set(gate["held"] + gate["regate"]) if gate else set()
    gate_out |= held_release
    # an interrupted prepare already holds its slot; prepare rolls it back and redoes it
    launch = [] if quota_hold or post_epic or disk_low or mem_hold or rate_hold else \
        [k for k in reprepare + picked if k not in gate_out]
    queued_out = [k for k in queued if k not in gate_out
                  and (not rate_hold or lanes[k].get("rate_retry_pending"))] \
        if not quota_hold and not post_epic and not disk_low and not mem_low else []
    gate_fulfil = bool(gate and gate["pending"] and gate["held"])
    rate_waiting = bool(set(rplan["limited"]) - set(rplan["retry"]))
    # a live integrate owns the main worktree until it exits: nothing else that
    # writes there (another integrate, close-out, retro) is handed out meanwhile
    main_busy = bool(live_integrate)
    # issue #45: epic_verify_command runs in the main worktree before the epic's retro
    ev_cmd = str(ctx.config.get("epic_verify_command") or "").strip()
    evs = _epic_verify_state(ctx)
    ev_live = op_live(evs.get("op"))
    ev_due = [e for e in retro_due if ev_cmd and str(e) not in evs["results"]]
    main_busy = main_busy or ev_live
    started_epics = {epic_of(k) for k, t in harness_tags(ctx).items() if "start" in t}
    started_epics |= {r["epic"] for r in rows if r["state"] in ("done", "inflight")}
    epic_start = sorted({epic_of(k) for k in launch if epic_of(k) not in started_epics})
    # with --epic, stories of other epics (even a stuck lane an earlier run left) don't keep the run going
    pending = [r["key"] for r in rows if r["state"] not in ("done", "parked", "out_of_scope")
               and (scope is None or r["epic"] in scope)]
    # something is held back only by memory (low now, or a requeued reclaimed lane still warming up)
    mem_waiting = bool(mplan["auto"] or (mem_low and (queued or picked or reprepare)))
    problems = []
    if head != sb:
        problems.append(f"主 worktree 当前分支是 {head!r}，不是 sprint 分支 {sb!r}")
    if merged and not main_busy:
        nxt = "post-merge"
    elif integrate and not main_busy:
        nxt = "integrate"
    elif retro_due and not main_busy:
        nxt = "epic-verify" if retro_due[0] in ev_due else "retro"
    elif gate_fulfil and not main_busy and not quota_hold and not disk_low:
        # pipeline.md §0.A.0 in the main worktree before anything the gate would stop starts
        nxt = "retro-gate"
    elif post_epic and not (running or live_prepare or live_integrate):
        nxt = "post-epic"
    elif disk_low and not (running or live_prepare or live_integrate) and (
            deferred_integrate or queued or ready or reprepare or pending):
        # nothing is compiling: the one moment a cleanup can't pull a cache from under a lane
        nxt = "disk-cleanup" if cleanup_due else "disk-low"
    elif disk_retry and not quota_hold:
        nxt = "disk-retry"
    elif mplan["retry"] and not quota_hold and not disk_low:
        nxt = "mem-retry"
    elif rplan["retry"] and not quota_hold and not disk_low:
        nxt = "rate-retry"
    elif gate and gate["regate"]:
        nxt = "regate"
    elif cgate and cgate["mode"] == "block" and not main_busy and not quota_hold and not (launch or queued_out):
        nxt = "codex-catchup"
    elif (launch or queued_out) and not quota_hold and not post_epic and not disk_low and not mem_low:
        nxt = "launch"
    elif mem_waiting and not quota_hold and not _mem_wait_live(ctx):
        # nothing wakes the dispatcher when memory comes back: a background mem-wait does
        nxt = "mem-wait"
    elif rate_waiting and not quota_hold and not _rate_wait_live(ctx):
        # nor when a rate limit lifts: a background rate-wait does
        nxt = "rate-wait"
    elif running or live_prepare or live_integrate or merged or integrate or retro_due or post_epic \
            or mem_waiting or rate_waiting or ev_live:
        nxt = "wait"
    elif not pending and not retro_due:
        nxt = "finished"
    else:
        nxt = "stalled"
    print(json.dumps({
        "next_action": nxt,
        "sprint_branch": sb,
        "main": {"branch": head, "clean": not dirty, "dirty": dirty[:20]},
        "slots": {"max": ctx.config["max_slots"], "busy": busy, "free": free},
        "post_merge": merged,
        "integrate": integrate,
        "launch": launch,
        "queued": queued_out,
        "post_epic": post_epic,
        "epic_start": epic_start,
        "retro_due": retro_due,
        "epic_verify": {"due": ev_due, "running": (evs.get("op") or {}).get("epic") if ev_live else None},
        "running": running,
        "preparing": live_prepare,
        "integrating": live_integrate,
        "orphaned": orphaned,
        "attention": attention,
        "quota_hold": quota_hold,
        "disk": {**disk, "cleanup_due": cleanup_due, "deferred_integrate": deferred_integrate},
        "disk_full": disk_full,
        "disk_retry": disk_retry,
        "memory": mem,
        "reclaimed": mplan["reclaimed"],
        "mem_retry": mplan["retry"],
        "mem_retry_warmup": mplan["warm"],
        "rate_limited": rplan["limited"],
        "rate_limit": rplan["info"],
        "rate_retry": rplan["retry"],
        "rate_probe": rplan["probe"],
        "rate_probe_warmup": rplan["warming"],
        "rate_hold": rate_hold,
        "rate_next_at": rplan["next_at"],
        "retro_gate": gate,
        "retro_gate_pending": (gate["held"] if gate and gate["pending"] else []),
        "regate": gate["regate"] if gate else [],
        "build_slots": build_slot_state(ctx),
        "pending_count": len(pending),
        "scope": _scope_summary(ctx, rows),
        "waiting": [{"key": r["key"], "reasons": r["reasons"]} for r in rows if r["state"] == "waiting"][:20],
        "external": [{"key": r["key"], "conditions": r["external"]} for r in rows if r["external"]],
        "parked": [r["key"] for r in rows if r["state"] == "parked"],
        # lanes that no longer hold back the serial order / barriers (blocked_policy=continue)
        "stuck_released": sorted(k for k, (s, _) in stages.items() if s in STUCK_STAGES)
        if ctx.config.get("blocked_policy") == "continue" else [],
        "decisions_pending": [r["id"] for r in _pending(ctx)],
        "flaky_repeat": flaky_repeats(ctx),
        # issue #44: codex reviews skipped and not caught up yet (retro gate: run.md §5)
        "codex_skipped": skipped,
        "codex_story_gate": cgate,
        "submodule_warn": sub_warn,
        "problems": problems,
    }, ensure_ascii=False, indent=2))
    return 0


def _scope_summary(ctx, rows):
    """issue #38: progress of this run's epics; None when the run is not limited."""
    scope = ctx.scope()
    if scope is None:
        return None
    mine = [r for r in rows if r["epic"] in scope]
    return {"epics": sorted(scope), "text": scope_text(scope),
            "total": len(mine), "done": sum(1 for r in mine if r["state"] == "done"),
            "parked": sum(1 for r in mine if r["state"] == "parked"),
            "out_of_scope_pending": sum(1 for r in rows if r["state"] == "out_of_scope")}


def cmd_board(ctx, a):
    rows, lanes, retro_due, epics = analyze(ctx)
    stages = {k: lane_stage(ctx, l) for k, l in lanes.items()}
    for k, (s, d) in list(stages.items()):
        # issue #45: the worker said B1's verification did not finish
        wv = _worker_verify(ctx, lanes[k]) if s in ("ready", "integrating", "held", "conflict") else {}
        if wv and lanes[k].get("phase") != "merged":
            stages[k] = (s, f"{d}（验证没跑完：{(wv.get('note') or '没写明')[:80]}）")
    order = {s: i for i, s in enumerate(PERSON_STAGES + ("ready", "integrating", "working", "preparing", "queued", "done", "abandoned"))}
    items = sorted(stages.items(), key=lambda kv: (order.get(kv[1][0], 99), kv[0]))
    pending = _pending(ctx)
    if a.json:
        print(json.dumps([{"key": k, "stage": s, "detail": d, "takeover": resume_hint(ctx, lanes[k])}
                          for k, (s, d) in items], ensure_ascii=False, indent=2))
        return 0
    zh = {"conflict": "合流冲突", "held": "已挂起", "blocked": "受阻", "failed": "失败", "quota": "配额耗尽",
          "crashed": "进程丢失", "disk_full": "磁盘写满", "reclaimed": "内存回收", "rate_limited": "限流", "ready": "待合流", "integrating": "合流中", "working": "执行中",
          "preparing": "准备中", "queued": "排队", "done": "完成", "abandoned": "已放弃"}
    ds = disk_state(ctx)
    if not ds["ok"]:
        st = read_json(ctx.state / DISK_FILE) or {}
        print(f"磁盘余量不足：{disk_text(ds)}。不派发新 lane，合流暂缓，在跑的 lane 不受影响；余量回来后自动恢复。")
        if st.get("cleanup_ran"):
            print(f"  disk_cleanup_command 已在 {st['cleanup_ran'].get('at', '')} 执行过一次，余量仍不够，需要人工腾出空间")
        elif str(ctx.config.get("disk_cleanup_command") or "").strip():
            print("  在跑的 lane 都结束后会执行一次 disk_cleanup_command")
    ms = mem_state(ctx)
    if not ms["ok"]:
        print(f"内存吃紧：{mem_text(ms)}。不派发新 lane，在跑的 lane 不受影响；内存回来后自动恢复。")
    rp = rate_plan(ctx, lanes, stages)
    if rp["hold"]:
        print(f"几路先后撞上账号用量上限（weekly limit），{_local_time(rp['next_at'])} 之前不派发新 lane；"
              "到点后先续跑一路，没再撞上限再放开其余的。")
    if rp["warming"]:
        print(f"限流后试跑中：{', '.join(rp['warming'])}（跑满 {RATE_PROBE_SEC // 60} 分钟没再撞上限，其余限流的几路再续跑）")
    queued = [k for k, (s_, _) in stages.items() if s_ == "queued"]
    gate = retro_gate_plan(ctx, lanes, stages, [r["key"] for r in rows if r["state"] == "ready"], queued)
    if gate and gate["pending"]:
        print(f"retro_gate=block：主 worktree 还有 {gate['pending']} 条 dev retro 项没兑现"
              f"（{gate['with_spec']} 条有 chore spec，{gate['no_spec']} 条没有），新 lane 先不派发；"
              "调度者会先按 pipeline.md §0.A.0 兑现。")
    elif gate and gate["regate"]:
        print(f"retro 项已兑现，这几路还是兑现之前开的，要先 regate：{', '.join(gate['regate'])}"
              f"（{SH_CMD} regate <KEY>）")
    bs = build_slot_state(ctx)
    if bs["max"] and (bs["holders"] or bs["waiting"]):
        held = "、".join(str(h.get("key")) for h in bs["holders"]) or "无"
        line = f"编译令牌 {len(bs['holders'])}/{bs['max']}（在编译：{held}）"
        if bs["waiting"]:
            line += f"，在等：{'、'.join(str(w.get('key')) for w in bs['waiting'])}"
        print(line)
    person = [(k, s, d) for k, (s, d) in items if s in PERSON_STAGES]
    cs = codex_skipped(ctx, rows)
    if person or cs["items"]:
        print("需要你处理：")
        for k, s, d in person:
            print(f"  [{zh.get(s, s)}] {k}  {d}")
            print(f"      接手：{resume_hint(ctx, lanes[k])}")
        for it in cs["items"]:
            print(f"  [codex 未补跑] {it['key']}  reason={it['reason']}  skipped_at={it['skipped_at'] or '?'}")
        if cs["items"]:
            print("      补跑：/super-harness:codex-catchup（--epic <N> 只补一个 epic）")
        for c in cs["consecutive"]:
            print(f"      epic {c['epic']} 连续两条被跳过（{'、'.join('+'.join(p) for p in c['pairs'])}），先补跑再往下走")
        if any(s == "disk_full" for _k, s, _d in person):
            print(f"  磁盘写满的几路一次重排：{SH_CMD} retry --disk-full")
        if any(s == "rate_limited" for _k, s, _d in person):
            print(f"  限流的几路到点后由调度者续跑；手工按到点顺序重排：{SH_CMD} retry --rate-limited")
        if ctx.config.get("blocked_policy") == "continue" and any(s in STUCK_STAGES for _k, s, _d in person):
            print("  （blocked_policy=continue：受阻、失败、挂起、冲突的这几路不挡串行顺序和 epic 屏障，依赖它们的 story 仍在等）")
    else:
        print("没有需要你处理的 lane。")
    if pending:
        print(f"待你确认（已按推荐项继续，{len(pending)} 条）：")
        def cut(t):
            return t if a.full or len(t) <= 80 else t[:78] + "…"
        for r in pending:
            where = "调度" if r["key"] == "-" else f"{r['key']} {r.get('stage', '')}".strip()
            print(f"  {r['id']} [{where}] {cut(r['question'])}")
            print(f"      采用：{cut(r['chosen'])}")
            if r.get("options"):
                print(f"      {_options_label(r)}：{cut(' / '.join(r['options']))}")
            if a.full and r.get("why"):
                print(f"      理由：{r['why']}")
        print(f"  全部确认：{SH_CMD} confirm --all；看全文：{SH_CMD} board --full 或 {SH_CMD} decisions；"
              f"推翻一条：{SH_CMD} override <ID> --answer \"<新决定>\"")
    live = [(k, s, d) for k, (s, d) in items if s in ("ready", "integrating", "working", "preparing", "queued")]
    if live:
        print("进行中：")
        for k, s, d in live:
            print(f"  [{zh.get(s, s)}] {k}  {d}")
    restored = [(k, lanes[k]["spec_restored"]) for k, (s, _d) in items
                if lanes[k].get("spec_restored") and s not in ("done", "abandoned")]
    if restored:
        print("spec 从备份恢复过（发现时只剩很少的字节，可能是磁盘写满时被截断）：")
        for k, r in restored:
            print(f"  {k}  {r.get('rel')}：{r.get('size')} → {r.get('backup_size')} 字节（{r.get('at', '')}），"
                  f"短版本留在 {r.get('short_copy')}")
    sub_left = [(k, x) for k, l in sorted(lanes.items()) for x in (l.get("submodule_leftover") or [])]
    if sub_left:
        print("子模块里没删的 lane 分支（还没并入主线）：")
        for k, x in sub_left[:20]:
            print(f"  {k}  {x}")
        print(f"  全部列出：{SH_CMD} submodule-branches")
    # issue #45: what merged lanes left for the epic retro (until it is done), and
    # epic_verify_command results of this run that did not pass
    left = [(k, n) for k, l in sorted(lanes.items()) if l.get("phase") in ("merged", "done")
            and epics.get(f"epic-{epic_of(k)}-retrospective", "done") != "done" for n in _lane_merge_notes(l) + _deferred_notes(ctx, l)]
    since = ctx.run_info().get("started_at") or ""
    for e, r in sorted(_epic_verify_state(ctx)["results"].items()):
        if r.get("status") not in ("passed", "skipped-unset", "not-run") and str(r.get("at") or "") >= since:
            left.append((f"epic {e}", f"epic_verify_command {r.get('status')}"
                         f"{'（' + r['detail'] + '）' if r.get('detail') else ''}，结果在 {epic_verify_path(ctx, e)}"))
    if left:
        print("合流时留下的问题（epic retro 会读到，不挡运行）：")
        for k, n in left[:30]:
            print(f"  {k}  {n}")
    sub_warn = _submodule_warnings(ctx, lanes)
    if sub_warn:
        print("子模块合流后没做完的步骤（issue #40/#41）：")
        for w in sub_warn[:20]:
            print(f"  {w['key']}  {w['text']}")
        if any(w["kind"] == "update" for w in sub_warn):
            print(f"  主 worktree 的子模块检出：{SH_CMD} submodule-update")
        if any(w["kind"] != "update" for w in sub_warn):
            print(f"  子模块主线前移和推送：修好原因后 {SH_CMD} submodule-advance")
    rep = flaky_repeats(ctx)
    if rep:
        print(f"反复被判为负载抖动的用例（{FLAKY_REPEAT} 路以上）：修用例，或登记为已知抖动")
        for r in rep:
            loads = "、".join("/".join(str(x) for x in (la or [])) or "?" for la in r["loadavg"])
            print(f"  {r['test']}  {r['count']} 次，{', '.join(r['lanes'])}；load average {loads}")
        print(f"  登记为已知抖动：{SH_CMD} flaky --known \"<用例>\" --note \"<原因>\"；明细：{SH_CMD} flaky --list")
    n_ready = sum(1 for r in rows if r["state"] == "ready")
    n_wait = sum(1 for r in rows if r["state"] == "waiting")
    n_done = sum(1 for r in rows if r["state"] == "done")
    n_parked = sum(1 for r in rows if r["state"] == "parked")
    sc = _scope_summary(ctx, rows)
    if sc:
        print(f"本次范围 epic {sc['text']}：完成 {sc['done']}/{sc['total']}"
              + (f"，挂起 {sc['parked']}" if sc["parked"] else "")
              + f"；范围外还有 {sc['out_of_scope_pending']} 条没做（不派发）")
    print(f"story：完成 {n_done} / 就绪未启动 {n_ready} / 等待依赖 {n_wait} / 挂起 {n_parked}"
          + (f"（全部 {len(rows)} 条）" if sc else "") + f"；slot {ctx.config['max_slots']}")
    ext = [r for r in rows if r["external"] and r["state"] == "waiting"]
    if ext:
        print("等待外部条件（满足后从依赖里删掉对应的 ext- 项）：")
        for r in ext:
            print(f"  {r['key']}  {', '.join(r['external'])}")
    if retro_due:
        print(f"待跑 retro：epic {', '.join(map(str, retro_due))}")
    return 0


# ----------------------------------------------------------------------- prepare

# Never copied into a lane: caches, and deploy/update backups under .claude/harness/.backup/.
def _skip_placed(rel: str) -> bool:
    name = rel.rsplit("/", 1)[-1]
    return name in ("__pycache__", ".DS_Store") or rel == ".claude/harness/.backup"


def _place(src: Path, dst: Path, link: bool, placed: list, rel: str):
    if _skip_placed(rel):
        return
    if link:
        if not os.path.lexists(dst):
            dst.parent.mkdir(parents=True, exist_ok=True)
            os.symlink(src, dst)
            placed.append(rel)
        return
    if src.is_dir() and not src.is_symlink():
        if not dst.exists():
            def _ignore(d, names, _base=src, _rel=rel):
                sub = os.path.relpath(d, _base)
                prefix = _rel if sub == "." else f"{_rel}/{sub}"
                return {n for n in names if _skip_placed(f"{prefix}/{n}")}
            shutil.copytree(src, dst, symlinks=True, ignore=_ignore)
            placed.append(rel)
            return
        for child in src.iterdir():
            _place(child, dst / child.name, False, placed, f"{rel}/{child.name}")
        return
    if not os.path.lexists(dst):
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst, follow_symlinks=False)
        placed.append(rel)


def _unignored_placed(wt: Path, placed: list) -> list:
    """Placed (untracked) paths that would dirty the lane worktree. bmad-build-auto
    refuses to start on a dirty tree, so these must be ignored by the project's
    .gitignore. super-harness never edits .git/info/exclude itself: it is shared by
    every worktree, so a rule added for a lane would also hide the user's files in
    the main worktree."""
    r = git(["status", "--porcelain", "-uall"], cwd=wt)
    untracked = [ln[3:] for ln in r.stdout.splitlines() if ln.startswith("?? ")]
    return sorted({p for p in placed if any(u == p or u.startswith(p + "/") for u in untracked)})


# Git tracking policy for .claude/harness/ (0.3.1+, written by
# scripts/ensure_gitignore.sh during init / update): deployed assets are ignored,
# the two user-edited configs are tracked.
HARNESS_DIR = ".claude/harness"
HARNESS_TRACKED_CONFIGS = (".claude/harness/harness-project-config.yaml", ".claude/harness/parallel.yaml")
HARNESS_GITIGNORE = ("/.claude/harness/*",) + tuple(f"!/{c}" for c in HARNESS_TRACKED_CONFIGS)


def _gitignore_hint(paths) -> list:
    # `/path` without a trailing slash matches files, directories and symlinks;
    # `path/` does not match a symlink (link_paths).
    # Under .claude/harness/ the policy applies instead of `/path`: the two configs
    # must be committed (COMMIT=), everything else is covered by the policy block.
    # A bare `/.claude/harness` would ignore the directory itself, and git cannot
    # re-include the configs inside an ignored directory.
    out = []
    for p in paths:
        p = p.rstrip("/")
        if p in HARNESS_TRACKED_CONFIGS:
            lines = [f"COMMIT={p}"]
        elif p == HARNESS_DIR or p.startswith(HARNESS_DIR + "/"):
            lines = [f"GITIGNORE={g}" for g in HARNESS_GITIGNORE]
        else:
            lines = [f"GITIGNORE=/{p}"]
        out += [ln for ln in lines if ln not in out]
    return out


def _hold(ctx, lane, kind: str, reason: str, *extra, code: int = 1):
    """Park a lane for a person: phase=held + hold_reason + hold_kind, then exit.
    tick shows held lanes under `attention` and never routes them anywhere, so a
    failure that a re-run can't fix doesn't turn into an endless retry loop."""
    lane["phase"] = "held"
    lane["hold_kind"] = kind
    lane["hold_reason"] = reason
    lane.pop("op", None)
    ctx.save_lane(lane)
    die(reason, f"HOLD_KIND={kind}", *extra, code=code)


def _record_child(ctx, lane):
    """on_start hook for run_group: persist the child's process group so a later
    run can kill it if this process is killed without cleaning up."""
    def rec(pid, start):
        op = lane.get("op")
        if op is not None:
            op["pgid"] = pid
            op["pgid_start"] = start
            ctx.save_lane(lane)
    return rec


def _run_op(ctx, lane, name: str, body):
    """Run body() with an in-progress marker (lane["op"]: pid + start time) on disk.
    The marker is cleared when body returns or exits through die()/sys.exit. If this
    process is killed (SIGKILL, or a signal that interrupted a child group) the
    marker stays, and the next run of the same command sees a dead marker: an
    unclean exit, which it counts (see MAX_INTERRUPTS)."""
    lane["op"] = op_record(name)
    ctx.save_lane(lane)
    clean = False
    try:
        rc = body()
        clean = True
        return rc
    except SystemExit:
        clean = True
        raise
    finally:
        if clean:
            cur = ctx.lane(lane["key"]) or lane
            if (cur.get("op") or {}).get("pid") == os.getpid():
                cur.pop("op", None)
            # an attempt that ended on its own resets the kill counter
            (cur.get("interrupted") or {}).pop(name, None)
            ctx.save_lane(cur)


def _reap_dead_op(lane):
    """Kill whatever the dead run's child process group left behind."""
    op = lane.pop("op", None) or {}
    if op.get("pgid"):
        kill_group(op["pgid"], op.get("pgid_start"))
    return op


def _rollback_interrupted_prepare(ctx, lane):
    """Undo a prepare that died mid-way (phase=preparing). No worker ever ran in it,
    so it is safe to drop — but only after proving that: the branch carries no
    commits beyond the recorded base and the story has no harness tags."""
    key, branch, wt = lane["key"], lane["branch"], Path(lane["worktree"])
    head = git(["rev-parse", "--verify", "--quiet", f"refs/heads/{branch}"], cwd=ctx.root).stdout.strip()
    unsafe = []
    if head and head != lane.get("base"):
        unsafe.append(f"分支 {branch} 上有 base 之后的提交（{head[:12]}）")
    if harness_tags(ctx).get(key):
        unsafe.append(f"已有 harness/{key}/* tag")
    if unsafe:
        _hold(ctx, lane, "prepare", "prepare 中断，但现场不像未启动的 lane：" + "；".join(unsafe), f"WORKTREE={wt}")
    if wt.exists():
        r = git(["worktree", "remove", "--force", str(wt)], cwd=ctx.root)
        if r.returncode != 0 and wt.exists():
            # `git worktree add` itself may have been cut off: the directory is not
            # (fully) registered. Only ever delete the exact path this lane created.
            if wt.parent.resolve() == ctx.wt_root.resolve() and wt.name == key:
                shutil.rmtree(wt)
            else:
                _hold(ctx, lane, "prepare", f"无法清理中断的 prepare 目录 {wt}：{r.stderr.strip()}", f"WORKTREE={wt}")
    git(["worktree", "prune"], cwd=ctx.root)
    if head:
        git(["branch", "-D", branch], cwd=ctx.root)
    print(f"ROLLED_BACK=上次 prepare 中断（{lane.get('updated_at', '')}），已清理后重做")


def cmd_prepare(ctx, a):
    key = a.key
    gate = _disk_gate(ctx, "这一路先不开 worktree")
    if gate is not None:
        return gate
    lane = ctx.lane(key)
    interrupts = 0
    if lane and lane.get("phase") == "preparing":
        if op_live(lane.get("op")):
            # a prepare started earlier (e.g. in the background) is still running:
            # rolling it back would delete the worktree under its feet
            print("STATUS=busy")
            print(f"REASON=lane {key} 的 prepare 正在运行（pid {lane['op'].get('pid')}），不要重复启动，等它结束")
            return EXIT_BUSY
        _reap_dead_op(lane)
        interrupts = int((lane.get("interrupted") or {}).get("prepare", 0)) + 1
        if interrupts > MAX_INTERRUPTS:
            lane.setdefault("interrupted", {})["prepare"] = interrupts
            _hold(ctx, lane, "prepare",
                  f"prepare 连续 {interrupts} 次在运行中被打断（会话结束或命令被杀；prepare_command 太慢？），"
                  "不再自动重做", f"WORKTREE={lane.get('worktree')}")
        _rollback_interrupted_prepare(ctx, lane)
        lane = None
    if lane and lane.get("phase") not in ("abandoned", "done"):
        die(f"lane {key} 已存在（phase={lane.get('phase')}）", f"WORKTREE={lane.get('worktree')}")
    sb = ctx.sprint_branch()
    base = git(["rev-parse", "--verify", "--quiet", f"refs/heads/{sb}"], cwd=ctx.root).stdout.strip()
    if not base:
        die(f"sprint 分支 {sb!r} 不存在")
    branch = f"{ctx.config.get('branch_prefix') or 'story/'}{key}"
    wt = ctx.wt_root / key
    lane = {"key": key, "epic": epic_of(key), "branch": branch, "worktree": str(wt), "sprint_branch": sb,
            "base": base, "created_at": now_iso(), "phase": "preparing", "attempts": 0, "placed": [], "notes": []}
    if interrupts:
        lane["interrupted"] = {"prepare": interrupts}
    # Leftovers this prepare didn't create: hold the lane (so tick stops offering
    # the story every round) but mark it foreign, so abandon never deletes them.
    leftovers = []
    if git(["rev-parse", "--verify", "--quiet", f"refs/heads/{branch}"], cwd=ctx.root).returncode == 0:
        leftovers.append(f"分支 {branch} 已存在")
    if os.path.lexists(wt):
        leftovers.append(f"目录 {wt} 已存在")
    if leftovers:
        lane["foreign"] = True
        _hold(ctx, lane, "foreign", "；".join(leftovers) + "：上一次的残留？确认无用后手工删掉，再 abandon --yes 重新排队",
              f"WORKTREE={wt}")
    return _run_op(ctx, lane, "prepare", lambda: _prepare_body(ctx, lane))


def _init_lane_submodules(ctx, lane, wt: Path):
    """issue #41: the submodules listed in `submodules` are cloned into the lane
    from the main worktree's submodule repository instead of the url in
    .gitmodules, so the merge commits integrate wrote there are always there.
    The url is overridden for this one command; the shared config keeps the real
    one. The lane works on its own branch <branch_prefix><KEY> in the submodule."""
    subs = ctx.config.get("submodules") or {}
    if not subs:
        return
    names = _gitmodules_paths(wt)
    for path in sorted(subs):
        name, sha, main = names.get(path), _gitlink_at(wt, "HEAD", path), ctx.root / path
        if not name or not sha:
            print(f"WARN=submodules 里的 {path} 不是这个仓库的子模块（.gitmodules 里没有，或者 sprint 分支上不是子模块指针），没有初始化")
            continue
        if not _is_repo_root(main):
            print(f"WARN=主 worktree 里没有检出子模块 {path}，lane 里没有初始化，交给 prepare_command")
            continue
        src = git(["rev-parse", "--absolute-git-dir"], cwd=main).stdout.strip()
        r = git([*SUB_FILE, "-c", f"submodule.{name}.url={src}", "submodule", "update", "--init", "--", path], cwd=wt)
        if r.returncode != 0:
            msg = f"lane 里初始化子模块 {path} 失败（来源 {src}）：{(r.stderr or r.stdout).strip()[-300:]}"
            print(f"WARN={msg}")
            lane.setdefault("notes", []).append(msg)
            continue
        # a fresh clone has no repository config: commit as the parent repository does
        for k in ("user.name", "user.email", "commit.gpgsign"):
            v = git(["config", "--get", k], cwd=wt).stdout.strip()
            if v and not git(["config", "--local", "--get", k], cwd=wt / path).stdout.strip():
                git(["config", "--local", k, v], cwd=wt / path)
        br = _sub_prefix(ctx, path) + lane["key"]
        c = git(["checkout", "-q", "-B", br], cwd=wt / path)
        if c.returncode != 0:
            print(f"WARN=子模块 {path} 里没能建本路的分支 {br}：{c.stderr.strip()[:200]}")
            br = ""
        else:
            lane.setdefault("submodule_branches", {})[path] = br
        print(f"SUBMODULE_INIT={path} {sha[:12]} {br or '(detached)'}")


def _prepare_body(ctx, lane):
    key, branch, wt, base = lane["key"], lane["branch"], Path(lane["worktree"]), lane["base"]

    def fail(reason, *extra):
        _hold(ctx, lane, "prepare", f"prepare 失败：{reason}", *extra)

    # the lane (with its base) is on disk before `worktree add`, so an interruption
    # anywhere from here on is rolled back by the next prepare
    ctx.wt_root.mkdir(parents=True, exist_ok=True)
    r = git(["worktree", "add", "-b", branch, str(wt), base], cwd=ctx.root)
    if r.returncode != 0:
        fail(f"git worktree add 失败：{r.stderr.strip()}")
    _init_lane_submodules(ctx, lane, wt)
    placed: list = []
    for rel in ctx.config.get("copy_paths") or []:
        src = ctx.root / rel
        if src.exists():
            _place(src, wt / rel, False, placed, rel.rstrip("/"))
    for rel in ctx.config.get("link_paths") or []:
        src = ctx.root / rel
        if src.exists():
            _place(src, wt / rel, True, placed, rel.rstrip("/"))
    broken = _bmad().broken_skill_links(wt)
    if broken:
        fail(f"lane 里 .claude/skills 有 {len(broken)} 个断链（{', '.join(broken[:3])}…），worker 会找不到 bmad-build-auto。"
             "BMad 7.x 装给多个 agent 时文件在 .agents/skills，把 `.agents/skills` 加进 parallel.yaml 的 copy_paths，"
             "然后 abandon --yes 再重新 prepare", f"WORKTREE={wt}")
    unignored = _unignored_placed(wt, placed)
    if unignored:
        fail("补进 lane 的未入库路径没有被 .gitignore 忽略，lane 会是脏的（bmad-build-auto 会拒绝启动）。"
             "把下面几行加进项目 .gitignore 并提交，然后 abandon --yes 再重新 prepare",
             *_gitignore_hint(unignored), f"WORKTREE={wt}")
    cmd = str(ctx.config.get("prepare_command") or "").strip()
    if cmd:
        env = dict(os.environ, SUPERH_KEY=key, SUPERH_WORKTREE=str(wt), SUPERH_MAIN_ROOT=str(ctx.root))
        timeout = int(ctx.config.get("prepare_timeout_sec") or 600)
        pr = run_group(["sh", "-c", cmd], cwd=wt, env=env, timeout=timeout, on_start=_record_child(ctx, lane))
        prep_out = (pr["out"] + pr["err"])[-4000:]
        if pr["timed_out"]:
            fail(f"prepare_command 超时（{timeout}s，它的整个进程组已结束）", f"WORKTREE={wt}", "OUTPUT<<", prep_out, ">>")
        if pr["rc"] != 0:
            fail(f"prepare_command 失败（exit={pr['rc']}）", f"WORKTREE={wt}", "OUTPUT<<", prep_out, ">>")
    dirty = [ln for ln in git(["status", "--porcelain", "-uall"], cwd=wt).stdout.splitlines() if ln.strip()]
    if dirty:
        fail("lane worktree 准备后不干净（bmad-build-auto 会拒绝启动）。把这些路径加进 .gitignore 或 prepare_command 里清掉",
             *[f"DIRTY={d}" for d in dirty[:30]], f"WORKTREE={wt}")
    lane["phase"] = "prepared"
    lane["placed"] = placed
    ctx.save_lane(lane)
    print("STATUS=ok")
    print(f"WORKTREE={wt}")
    print(f"BRANCH={branch}")
    print(f"BASE={base}")
    for p in placed:
        print(f"PLACED={p}")
    return 0


# ------------------------------------------------------------------------ launch

def render_worker_prompt(ctx, lane, attempt) -> str:
    tpl_path = ctx.harness_dir / "prompts" / "worker.md"
    if not tpl_path.exists():
        die(f"没找到 {tpl_path}：先跑 /super-harness:init")
    text = tpl_path.read_text(encoding="utf-8")
    notes = (read_json(_notes_path(ctx, lane["key"])) or {}).get("entries") or []
    subs = {
        "KEY": lane["key"], "WORKTREE": lane["worktree"], "BRANCH": lane["branch"],
        "SPRINT_BRANCH": lane["sprint_branch"], "ATTEMPT": str(attempt),
        "SUPERH": f"python3 {ctx.harness_scripts / 'superh.py'}", "MAIN_ROOT": str(ctx.root),
        "DECISION_MODE": str(ctx.config.get("decision_mode") or "proceed"),
        "CLARIFICATIONS": _clarifications_text(notes) or "（没有）",
        "RUNTIME_NOTES": _runtime_notes(ctx, lane, attempt) or "（没有）",
    }
    for k, v in subs.items():
        text = text.replace("{{" + k + "}}", v)
    return text


def _worker_submodule_note(ctx, lane) -> str:
    """issue #40: a worker fast-forwarded the shared submodule mainline before its
    lane merged. The worker gets the rule with this lane's own branch names."""
    decl = _gitmodules_paths(ctx.root)
    if not decl:
        return ""
    subs = ctx.config.get("submodules") or {}
    rec = lane.get("submodule_branches") or {}
    lines = []
    for path in sorted(decl):
        br = rec.get(path) or f"{_sub_prefix(ctx, path)}{lane['key']}"
        if path in subs:
            push = _sub_opt(ctx, path, "push")
            lines.append(f"- `{path}`：prepare 已经从主 worktree 的子模块仓库初始化，检出在本路分支 `{br}`。主线 `{subs[path]}` "
                         f"由 integrate 合流时快进{f'，并推到 `{push}`' if push else ''}"
                         f"{'，本机的上游仓库也由它快进' if _sub_opt(ctx, path, 'advance_mode') else ''}。")
        else:
            lines.append(f"- `{path}`：parallel.yaml 没有列出，本路分支用 `{br}`（在子模块里 `git switch -c {br}`），"
                         "主线在合流之后由人处理。")
    return ("**子模块（仓库有 .gitmodules）**：子模块里的改动只提交到本路自己的分支，再在父仓库提交子模块指针。"
            "不要快进、合并或推送子模块的共享主线，也不要把提交推到上游 remote 的主线分支，项目惯例或 spec 写了直接快进的也一样："
            "lane 模式下主线由 integrate 合流时前移。子 agent 拿到的 prompt 后缀里有同样的规则。\n" + "\n".join(lines))


def _runtime_notes(ctx, lane, attempt) -> str:
    """Per-run rules for the worker: build slots (issue #34) and a keep patch from
    an interrupted bad_spec loop whose changes are no longer in the worktree."""
    out = []
    n = _build_slot_count(ctx)
    if n > 0:
        sh = f"python3 {ctx.harness_scripts / 'superh.py'}"
        out.append(
            f"**编译令牌**：parallel.yaml 配了 `build_slots: {n}`，整台机器同一时间最多 {n} 路在编译。"
            f"编译、测试命令（项目验证命令、cargo / npm / mvn / go / gradle 的 build、test、check、clippy 之类）"
            f"一律写成 `{sh} build-slot -- <命令>`。拿不到令牌时它会等，看起来像卡住，这是正常的，不要因此结束或重试。"
            "子 agent 拿到的 prompt 后缀（harness-prompt-suffix）里已经带着这条，不用你再转述。")
    seqs = ctx.config.get("sequences") or {}
    if seqs:
        tops = sequence_tops(ctx, lane.get("sprint_branch") or ctx.sprint_branch())
        what = "；".join(f"{name}（`{seqs[name]}`）现在最大是 {tops.get(name) if tops.get(name) is not None else '无'}"
                        for name in seqs)
        out.append(
            f"**几路共用的递增编号**：{what}。新建这类文件时接着 sprint 分支上的最大编号往下编。别的路先合入、"
            "撞了号时，合流脚本会把本路新建的文件按合流顺序顺延，并把本 story 改过的文件里对旧文件名的引用一起改掉"
            "（配了 sequence_renumber_command 时还会执行它）。所以引用这些文件时写完整的文件名（不带扩展名也行），"
            "不要只写一个数字，也不要为了避开撞号自己跳号。")
    rg = lane.get("regated") or {}
    if rg.get("for_attempt") == attempt and rg.get("dirty"):
        out.append(
            f"**retro gate 之后续作**（issue #39）：上一次 B1 的 Finalize 提交被 retro_gate 拦下。调度者已经在主 worktree "
            f"兑现了 retro 项，用 `superh.py regate` 把这一路 rebase 到 sprint 分支（`{str(rg.get('onto'))[:12]}`），"
            "放回了没提交的改动，`harness/<KEY>/start` 和 spec 的 `baseline_revision` 也挪好了。harness-state 给出 "
            "`build-verify` 而工作区不干净时，按 pipeline.md §3.3 (c) 的「续作」先补上 Finalize 的提交，再接着验收。")
    rp = lane.get("repair") or {}
    if rp:
        cmd = str(ctx.config.get("verify_command") or "").strip()
        tail = ""
        try:
            tail = "\n".join(Path(rp["log"]).read_text(encoding="utf-8", errors="replace").splitlines()[-40:])[-3000:]
        except (OSError, KeyError):
            pass
        how = f"合流验证命令是 `{cmd}`" if rp.get("kind") == "verify" else \
            f"验收命令是 `python3 .claude/harness/scripts/harness-commit.py build-verify {lane['key']}`"
        out.append(
            f"**合流验证失败，先修它**（issue #61）：这一路 B0 到 B3 都做完了，合流时没通过（{rp.get('reason')}）。{how}，"
            f"完整输出在 `{rp.get('log')}`，末尾见下。这一次只做修复，harness-state 给出 `sync` 也先不要回报：\n"
            "1. 读完整输出，派一个 general-purpose 子 agent 修（prompt 带上失败输出、spec 路径和下面的要点，末尾接 "
            "`harness-prompt-suffix.py 4 --file` 的输出，description 写 `<KEY> verify repair`）。只改让验证失败的地方，不改验收标准，"
            "不删用例、不放宽断言来让它通过。\n"
            "2. 在 lane worktree 里重跑失败的命令，通过后在 spec `## Auto Run Result` 之后加一节「### 合流验证失败的修复」，"
            "写明原因、改了什么、重跑结果；然后 `git add -- <改过的文件>`，`git commit -m \"fix(<KEY>): <一句话>\"`。\n"
            "3. 跑 `build-verify`，`STATUS=ok` 且工作区干净后回报 `ready`。判断不是这一路的问题、或者修不好，回报 `blocked` 写明依据。\n"
            + ("调度者给的要点：" + "；".join(rp["notes"]) + "\n" if rp.get("notes") else "")
            + ("```text\n" + tail.replace("```", "~~~") + "\n```" if tail else ""))
    sub_note = _worker_submodule_note(ctx, lane)
    if sub_note:
        out.append(sub_note)
    if attempt > 1:
        pend = _keep_patch_pending(ctx, lane["key"], Path(lane["worktree"]))
        for p in pend:
            out.append(
                f"**bad_spec 回环的 KEEP 补丁**：上一次 worker 在 B1 的 bad_spec 回环里回退代码之前，把第一次实现存成了 "
                f"`{p}`，现在工作树里没有这些改动。续跑 B1 时在 Build intent 末尾加一句：「按 spec Change Log 的 KEEP "
                f"重新实现时，第一次实现见 `{p}`，可以 `git apply` 之后按改过的 spec 修改，不要从头重写」。")
    return "\n\n".join(out)


# Tool-result texts Claude Code returns when a call was started in the background
# instead of being waited on (issue #16). A headless `claude -p` exits as soon as
# the worker ends its turn, and takes those background tasks with it.
BG_LAUNCH_MARKERS = (("agent", "Async agent launched"), ("bash", "running in background with ID"))


def _bg_launch_kind(evt):
    """`agent` / `bash` when a stream event is the worker's own tool result for a
    call that went to the background, else None. Events from nested sub-agents
    carry a parent_tool_use_id and are ignored: only the worker's own turn ending
    kills the process."""
    if evt.get("type") != "user" or evt.get("parent_tool_use_id"):
        return None
    content = (evt.get("message") or {}).get("content")
    if not isinstance(content, list):
        return None
    for block in content:
        if not isinstance(block, dict) or block.get("type") != "tool_result":
            continue
        body = block.get("content")
        if isinstance(body, list):
            body = " ".join(str(b.get("text", "")) for b in body if isinstance(b, dict))
        body = str(body or "")
        for kind, marker in BG_LAUNCH_MARKERS:
            if marker in body:
                return kind
    return None


# issue #21: the worker appends `harness-prompt-suffix.py <stage> --file` output
# (a short reference ending in `[harness-suffix <stage> <sha8>]`) to every
# dispatch that runs bmad-build-auto or the codex fix round. Pasting the full
# suffix by hand went wrong three times: the subagent got a placeholder instead
# of the answer policy and the project context, and nothing noticed. launch now
# reads the worker's own Agent calls from the stream and reports a dispatch that
# carries neither the reference (with its file present) nor the inline suffix.
SUFFIX_MARKER_RE = re.compile(r"\[harness-suffix ([\w-]+) ([0-9a-f]{8})\]")
SUFFIX_NEEDED_HINTS = ("bmad-build-auto", "## Build intent", "codex-review.md", "Codex Review Handling")


def _suffix_audit(ctx, evt):
    """[{description, stage, length, tail}] for the worker's own Agent / Task calls
    in this stream event whose prompt should carry the harness suffix but doesn't."""
    if evt.get("type") != "assistant" or evt.get("parent_tool_use_id"):
        return []
    content = (evt.get("message") or {}).get("content")
    if not isinstance(content, list):
        return []
    out = []
    for block in content:
        if not isinstance(block, dict) or block.get("type") != "tool_use" or block.get("name") not in ("Agent", "Task"):
            continue
        inp = block.get("input") or {}
        prompt = str(inp.get("prompt") or "")
        if not any(h in prompt for h in SUFFIX_NEEDED_HINTS):
            continue
        ok = any((ctx.state / "suffix" / f"{m.group(1)}-{m.group(2)}.md").is_file()
                 for m in SUFFIX_MARKER_RE.finditer(prompt))
        ok = ok or ("代答政策" in prompt and "项目语境" in prompt)
        if ok:
            continue
        if "follow-up review" in prompt or "follow-up" in str(inp.get("description") or "").lower():
            stage = "B3"
        elif "Codex Review Handling" in prompt or "codex-review.md" in prompt:
            stage = "B2.3"
        else:
            stage = "B1"
        out.append({"description": str(inp.get("description") or "")[:120], "stage": stage,
                    "length": len(prompt), "tail": prompt.strip()[-60:].replace("\n", " ")})
    return out


_MODEL_ALIASES = ("opus", "sonnet", "haiku", "fable")


def _model_mismatch(configured: str, actual: str) -> bool:
    """worker_model set but the worker's init event names another model (issue #18)."""
    c = re.sub(r"\[.*?\]$", "", (configured or "").strip().lower())
    a = (actual or "").strip().lower()
    if not c or not a or c in ("default", "opusplan"):
        return False
    if c in _MODEL_ALIASES:
        return c not in a
    return not (a.startswith(c) or c.startswith(a))


def _orphan_containers(wt: Path) -> list:
    """Running docker containers with a mount at or under the lane worktree. Once
    the worker has exited nothing in that lane should still be running: a build
    container a sub-agent started is left behind when `claude -p` exits under it
    (issue #16). Reported, never stopped. No docker, or docker failing, → []."""
    docker = shutil.which("docker")
    if not docker:
        return []
    try:
        ids = subprocess.run([docker, "ps", "-q", "--no-trunc"], capture_output=True, text=True,
                             timeout=15).stdout.split()
        if not ids:
            return []
        info = json.loads(subprocess.run([docker, "inspect", *ids], capture_output=True, text=True,
                                         timeout=15).stdout or "[]")
    except (OSError, subprocess.SubprocessError, ValueError):
        return []
    root = os.path.realpath(wt)
    out = []
    for c in info if isinstance(info, list) else []:
        for m in (c.get("Mounts") or []) if isinstance(c, dict) else []:
            src = os.path.realpath(str(m.get("Source") or "")) if m.get("Source") else ""
            if src and (src == root or src.startswith(root + os.sep)):
                out.append(f"{str(c.get('Id', ''))[:12]} {str(c.get('Name', '')).lstrip('/')}".strip())
                break
    return out


def _print_orphans(wt: Path):
    orphans = _orphan_containers(wt)
    for c in orphans:
        print(f"ORPHAN_CONTAINER={c}")
    if orphans:
        print(f"WARN=还有 {len(orphans)} 个容器挂载着这一路的 worktree，worker 已经退出，它们多半是子 agent 起的、"
              "没人管了。确认后用 docker stop <id> 停掉")


def cmd_launch(ctx, a):
    key = a.key
    lane = ctx.lane(key)
    if not lane:
        die(f"lane {key} 不存在，先 prepare")
    if lane.get("phase") != "prepared":
        prev = read_json(ctx.lane_path(key, "proc"))
        # proc.json is written before the claude process is spawned, so a launched
        # lane without a proc record for its current attempt never started a worker.
        never_started = lane.get("phase") == "launched" and (
            not prev or prev.get("attempt") != lane.get("attempts"))
        if not never_started:
            die(f"lane {key} phase={lane.get('phase')}，只有 prepared 能 launch（失败重跑先 retry）")
        print("NOTE=上次 launch 在启动 worker 之前中断，重新启动")
    wt = Path(lane["worktree"])
    if not wt.is_dir():
        die(f"worktree {wt} 不存在")
    claude = shutil.which(str(ctx.config.get("claude_bin") or "claude"))
    if not claude:
        die("找不到 claude CLI（config.claude_bin）")
    gate = _disk_gate(ctx, "worker 先不启动")
    if gate is not None:
        return gate
    gate = _mem_gate(ctx, "worker 先不启动")
    if gate is not None:
        return gate
    # The env check can take minutes while the lane still reads as `queued`; a
    # launch marker (shown as `preparing`) keeps tick from handing it out again,
    # and a second launch of the same key backs off.
    with _guard(ctx, ".launch.guard"):
        cur = ctx.lane(key) or lane
        if op_live(cur.get("op")):
            print("STATUS=busy")
            print(f"REASON=lane {key} 的 {cur['op'].get('name')} 正在运行（pid {cur['op'].get('pid')}），不要重复启动")
            return EXIT_BUSY
        if cur.get("phase") != lane.get("phase") or cur.get("attempts") != lane.get("attempts"):
            die(f"lane {key} 在这次 launch 开始后被改动过（phase={cur.get('phase')}），不启动")
        if cur.get("op"):
            _reap_dead_op(cur)
        lane = cur
        lane["op"] = op_record("launch")
        ctx.save_lane(lane)
    try:
        env_state = _ensure_env(ctx, lane)
        res_state = _acquire_resources(ctx, lane) if env_state["ok"] else {"ok": True}
    finally:
        lane.pop("op", None)
    if not env_state["ok"]:
        _hold(ctx, lane, "env", f"worker 没有启动：{env_state['detail']}", f"WORKTREE={wt}",
              "ENV_OUTPUT<<", env_state["output"], ">>")
    if env_state["healed"]:
        print(f"SELF_HEAL=env-up {env_state['detail']}")
        lane.setdefault("notes", []).append(f"self-heal before launch: {env_state['detail']}")
    if not res_state["ok"]:
        _hold(ctx, lane, "resource", f"worker 没有启动：{res_state['detail']}", f"WORKTREE={wt}",
              "RESOURCE_OUTPUT<<", res_state["output"], ">>")
    for ln in _spec_guard(ctx, lane, restore=True):
        print(ln)
    attempt = int(lane.get("attempts") or 0) + 1
    prompt = render_worker_prompt(ctx, lane, attempt)
    ctx.logs.mkdir(parents=True, exist_ok=True)
    stem = ctx.logs / f"{key}.attempt-{attempt}"
    write_atomic(Path(f"{stem}.prompt.md"), prompt)
    lane["attempts"] = attempt
    lane["phase"] = "launched"
    if lane.pop("rate_retry_pending", None):
        lane["rate_probe_attempt"] = attempt     # the first attempt after a rate limit (issue #45)
    ctx.save_lane(lane)
    configured = str(ctx.config.get("worker_model") or "")
    proc_rec = {"key": key, "attempt": attempt, "pid": os.getpid(), "pid_start": proc_start_time(os.getpid()),
                "started_at": now_iso(), "session_id": None, "exit_code": None, "log": f"{stem}.stream.jsonl",
                "follower": _follower(), "output": os.environ.get("SUPERH_OUTPUT_FILE") or "",
                "model_config": configured or f"(跟随 settings：{_settings_model() or '默认'})"}
    write_json(ctx.lane_path(key, "proc"), proc_rec)

    env = {k: v for k, v in os.environ.items() if not k.startswith(SCRUB_ENV_PREFIXES)}
    env.update(SUPERH_KEY=key, SUPERH_ATTEMPT=str(attempt), SUPERH_WORKTREE=str(wt),
               SUPERH_MAIN_ROOT=str(ctx.root), SUPERH_BUILD_SLOTS=str(_build_slot_count(ctx)))
    for k in ("SUPERH_BUILD_SLOT", "SUPERH_DETACHED", "SUPERH_FOLLOWER_PID", "SUPERH_OUTPUT_FILE", "SUPERH_LOCK_PID"):
        env.pop(k, None)
    cmd = [claude, "-p", "--output-format", "stream-json", "--verbose",
           "--permission-mode", str(ctx.config.get("worker_permission_mode") or "default")]
    if ctx.config.get("worker_model"):
        cmd += ["--model", str(ctx.config["worker_model"])]
    result_evt = None
    sampler = _MemSampler(ctx, key, attempt)
    with open(f"{stem}.prompt.md", "rb") as fin, open(f"{stem}.stream.jsonl", "w", encoding="utf-8") as flog, \
            open(f"{stem}.stderr.log", "w", encoding="utf-8") as ferr:
        p = subprocess.Popen(cmd, cwd=wt, env=env, stdin=fin, stdout=subprocess.PIPE, stderr=ferr, text=True)
        sampler.start()
        proc_rec["child_pid"] = p.pid
        proc_rec["child_start"] = proc_start_time(p.pid)
        write_json(ctx.lane_path(key, "proc"), proc_rec)
        log_ok = True
        for line in p.stdout:
            if log_ok:
                try:
                    flog.write(line)
                    flog.flush()
                except OSError as e:
                    # disk full (issue #31): keep draining the worker's output so it isn't
                    # blocked on a full pipe; the error itself is the evidence for disk_full
                    log_ok = False
                    proc_rec["log_write_error"] = str(e)
                    _try_write_json(ctx.lane_path(key, "proc"), proc_rec)
            try:
                evt = json.loads(line)
            except ValueError:
                continue
            if not isinstance(evt, dict):
                continue
            if evt.get("session_id") and not proc_rec.get("session_id"):
                proc_rec["session_id"] = evt["session_id"]
                _try_write_json(ctx.lane_path(key, "proc"), proc_rec)
            if evt.get("type") == "system" and evt.get("subtype") == "init" and evt.get("model") \
                    and not proc_rec.get("model"):
                # the model the worker really runs on (issue #17: an empty worker_model
                # follows ~/.claude/settings.json, which any other session's /model changes)
                proc_rec["model"] = str(evt["model"])
                _try_write_json(ctx.lane_path(key, "proc"), proc_rec)
            if evt.get("type") == "result":
                result_evt = evt
            miss = _suffix_audit(ctx, evt)
            if miss:
                proc_rec.setdefault("suffix_missing", []).extend(miss)
                _try_write_json(ctx.lane_path(key, "proc"), proc_rec)
            kind = _bg_launch_kind(evt)
            if kind:
                bg = proc_rec.setdefault("bg_launches", {})
                bg[kind] = bg.get(kind, 0) + 1
                _try_write_json(ctx.lane_path(key, "proc"), proc_rec)
        rc = p.wait()
    avail = sampler.stop()
    proc_rec["exit_code"] = rc
    proc_rec["ended_at"] = now_iso()
    if rc < 0:
        proc_rec["signal"] = -rc
    if avail is not None:
        proc_rec["mem_available_at_exit_gb"] = avail
    if result_evt:
        proc_rec["result_text"] = str(result_evt.get("result") or "")[-3000:]
        proc_rec["is_error"] = bool(result_evt.get("is_error"))
        proc_rec["cost_usd"] = result_evt.get("total_cost_usd")
        proc_rec["num_turns"] = result_evt.get("num_turns")
        if result_evt.get("api_error_status") is not None:
            proc_rec["api_error_status"] = result_evt.get("api_error_status")
        # issue #45: the worker's own session hit the API rate limit
        proc_rec["rate_limit"] = rate_limit_info(result_evt)
    ds = disk_state(ctx)
    if not ds["ok"]:
        proc_rec["disk_low_at_exit"] = disk_text(ds)
    res = read_json(ctx.lane_path(key, "result")) or {}
    if res.get("attempt") != attempt:
        proc_rec["exit_state"] = _worker_exit_state(ctx, key, wt)
    if not _try_write_json(ctx.lane_path(key, "proc"), proc_rec):
        # nothing left to record it with: lane_stage reads the missing exit code as
        # a lost worker and, with the disk still low, as disk_full
        print("WARN=退出记录没写成（磁盘满？），这一路会显示为进程丢失或磁盘写满")
    cur = ctx.lane(key) or lane
    before = cur.get("spec_backup")
    guard = _spec_guard(ctx, cur, restore=False)
    rl = proc_rec.get("rate_limit")
    reported = (read_json(ctx.lane_path(key, "result")) or {}).get("attempt") == attempt
    if rl and not reported:
        cur.update(rate_limit_until=rl["until"], rate_limit_kind=rl["kind"], rate_limited_at=rl["at"],
                   rate_limit_attempt=attempt, rate_limit_text=rl["text"])
    if cur.get("spec_backup") != before or (rl and not reported):
        cur["updated_at"] = now_iso()
        _try_write_json(ctx.lane_path(key), cur)
    stage, detail = lane_stage(ctx, ctx.lane(key))
    print(f"LANE={key}")
    print(f"EXIT_CODE={rc}")
    print(f"STAGE={stage}")
    print(f"DETAIL={detail}")
    print(f"SESSION={proc_rec.get('session_id')}")
    es = proc_rec.get("exit_state")
    if es:
        print(f"EXIT_STATE=spec_status={es.get('spec_status') or '-'} dirty={es.get('dirty')}")
    print(f"WORKER_MODEL={proc_rec.get('model') or '?'}（配置：{proc_rec['model_config']}）")
    if _model_mismatch(configured, proc_rec.get("model") or ""):
        print(f"WARN=worker 实际用的模型 {proc_rec.get('model')} 和 parallel.yaml 的 worker_model {configured} 对不上，"
              "检查 claude 版本是否认得这个模型名，或者 ANTHROPIC_MODEL 之类的环境变量是否改掉了它")
    for ln in guard:
        print(ln)
    if stage == "disk_full":
        print(f"DISK=low（{disk_text(ds)}）" if not ds["ok"] else "DISK=ok")
    if stage == "reclaimed":
        print(f"MEM={'ok' if mem_state(ctx)['ok'] else 'low'}（{mem_text(mem_state(ctx))}）")
    if stage == "rate_limited" and rl:
        print(f"RATE_LIMIT={rl['kind']}")
        print(f"RATE_LIMIT_UNTIL={rl['until']}（{_local_time(rl['until'])}）")
    for m in proc_rec.get("suffix_missing") or []:
        print(f"PROMPT_SUFFIX_MISSING={m['stage']} {m['description']}（prompt {m['length']} 字，结尾：{m['tail']}）")
    if proc_rec.get("suffix_missing"):
        _audit_suffix_decisions(ctx, key, proc_rec["suffix_missing"], attempt)
    _import_spec_decisions_lane(ctx, ctx.lane(key) or lane)
    _print_orphans(wt)
    _leftovers(ctx, key, stop=True)   # the worker is gone, nobody reads their output any more
    return 0


# issue #42: a worker that ends its turn while a sub-agent it dispatched is still
# working exits with the spec mid-way and uncommitted work in the tree. Recorded at
# exit so lane_stage can say so instead of a bare "exited without a report".
MID_SPEC_STATUSES = ("draft", "ready-for-dev", "in-progress", "in-review", "review")


def _worker_exit_state(ctx, key, wt: Path) -> dict:
    rel = _lane_spec(ctx, key, wt)
    st = _spec_status_of(wt / rel) if rel else None
    return {"spec": rel, "spec_status": st, "dirty": len(_wt_dirty(wt))}


def _mid_spec_exit(proc) -> str:
    """Detail fragment when the worker exited with the spec mid-way and a dirty tree."""
    es = proc.get("exit_state") or {}
    if es.get("spec_status") in MID_SPEC_STATUSES and es.get("dirty"):
        return (f"worker 退出时 spec 还是 {es['spec_status']}、工作区有 {es['dirty']} 个未提交的改动，"
                "多半是它派的子 agent 还没做完、它就结束了本轮（issue #42）")
    return ""


def cmd_watch(ctx, a):
    """Block until an orphaned worker (launch process gone, claude still running)
    exits, so the dispatcher, which runs this in the background, gets woken up.
    Returns at once when there is nothing to watch."""
    key = a.key
    op = (ctx.lane(key) or {}).get("op") or {}
    if op.get("name") == "integrate" and op_live(op):
        # a detached integrate whose copier is gone (issue #61)
        write_json(ctx.lane_path(key, "watch"), {"key": key, "op_pid": op.get("pid"), "pid": os.getpid(),
                                                 "pid_start": proc_start_time(os.getpid()), "started_at": now_iso()})
        while op_live(op):
            time.sleep(max(0.2, float(a.interval)))
        out = ctx.logs / f"{key}.integrate.out"
        print("STATUS=ok")
        print(f"LANE={key}")
        print(f"STAGE={lane_stage(ctx, ctx.lane(key) or {'key': key})[0]}")
        print(f"INTEGRATE_OUTPUT={out}")
        print("NEXT=读 INTEGRATE_OUTPUT 里的完整输出，按 run.md §3 处理（没有 SUPERH_EXIT 行，按 STATUS= 判断）")
        return 0
    proc = read_json(ctx.lane_path(key, "proc")) or {}
    if not proc or proc.get("exit_code") is not None:
        print("STATUS=ok")
        print("REASON=没有在跑的 worker")
        return 0
    write_json(ctx.lane_path(key, "watch"), {"key": key, "attempt": proc.get("attempt"), "pid": os.getpid(),
                                             "pid_start": proc_start_time(os.getpid()), "started_at": now_iso()})
    interval = max(0.2, float(a.interval))
    while (proc_matches(proc.get("pid"), proc.get("pid_start"), ("superh",))
           or _worker_child_alive(ctx, proc)):
        time.sleep(interval)
        cur = read_json(ctx.lane_path(key, "proc")) or {}
        if cur.get("attempt") != proc.get("attempt") or cur.get("exit_code") is not None:
            break
    stage, detail = lane_stage(ctx, ctx.lane(key) or {"key": key})
    print("STATUS=ok")
    print(f"LANE={key}")
    print(f"STAGE={stage}")
    print(f"DETAIL={detail}")
    if proc.get("output"):
        print(f"LAUNCH_OUTPUT={proc['output']}（launch 的完整输出，里面的 WARN=、ORPHAN_CONTAINER= 等行照 run.md §2 处理）")
    return 0


def cmd_report(ctx, a):
    key = a.key
    lane = ctx.lane(key)
    if not lane:
        die(f"lane {key} 不存在")
    attempt = int(os.environ.get("SUPERH_ATTEMPT") or lane.get("attempts") or 0)
    halt = a.halt or ""
    if a.halt_file:
        try:
            halt = Path(a.halt_file).read_text(encoding="utf-8")
        except OSError as e:
            halt = f"(读 halt 文件失败：{e})"
    wt = Path(lane["worktree"])
    head = git(["rev-parse", "HEAD"], cwd=wt).stdout.strip() if wt.is_dir() else ""
    if a.status == "ready" and a.codex_skip_reason and not git(
            ["rev-parse", "--verify", "--quiet", f"refs/tags/harness/{key}/followup"], cwd=ctx.root).stdout.strip():
        # issue #44: with codex skipped, the follow-up review is the only second look
        print("STATUS=error")
        print(f"REASON=codex 被跳过（{a.codex_skip_reason}）时 B3 follow-up review 必跑（pipeline.md §1 B3，"
              f"加对抗 reviewer 补位），但没有 harness/{key}/followup tag。先跑 B3，build-verify 通过、打好 tag 再回报 ready")
        return 1
    if a.status == "ready" and wt.is_dir():
        bad = _not_closed_out(ctx, key, wt, a.unchecked_note)
        if bad:
            print("STATUS=error")
            print("REASON=" + bad)
            return 1
    res = {"key": key, "attempt": attempt, "status": a.status, "summary": a.summary or "",
           "codex_skip_reason": a.codex_skip_reason or "", "followup_note": a.followup_note or "",
           "halt": halt[-8000:], "head": head, "reported_at": now_iso()}
    if a.verify == "incomplete":
        # issue #45: B1's tests did not all run; integrate runs verify_command whether rebased or not
        res["verify"] = "incomplete"
        res["verify_note"] = (a.verify_note or "")[-2000:]
    if (a.unchecked_note or "").strip():
        res["unchecked_note"] = a.unchecked_note.strip()[:1000]
    write_json(ctx.lane_path(key, "result"), res)
    print("STATUS=ok")
    return 0


def _not_closed_out(ctx, key: str, wt: Path, unchecked_note: str) -> str:
    """Why this lane is not `ready` yet although its spec is done (issue #63); the same
    things harness-commit.py build-sync would stop on after the merge."""
    rel = _lane_spec(ctx, key, wt)
    if not rel or not (wt / rel).is_file():
        return ""
    hs = _harness_spec_mod()
    if hs.parse_frontmatter(str(wt / rel)).get("followup_review_recommended") is True and not git(
            ["rev-parse", "--verify", "--quiet", f"refs/tags/harness/{key}/followup"], cwd=ctx.root).stdout.strip():
        return (f"{rel} 写着 followup_review_recommended: true，但没有 harness/{key}/followup tag。先按 pipeline.md §1 B3 跑 "
                "follow-up review，build-verify 通过、打好 tag 再回报 ready")
    todo, total = hs.unchecked_tasks(str(wt / rel)) if hasattr(hs, "unchecked_tasks") else (0, 0)
    if todo and not (unchecked_note or "").strip():
        return (f"{rel} 的 Tasks 还有 {todo}/{total} 个勾选框没勾。逐条核对：做完的勾上并提交，没做的补做；确实不做的，"
                "回报时加 --unchecked-note \"<哪几条、为什么不做>\"")
    return ""


# --------------------------------------------------------------------- integrate

def _rebase_in_progress(wt: Path) -> bool:
    for name in ("rebase-merge", "rebase-apply"):
        p = git(["rev-parse", "--git-path", name], cwd=wt).stdout.strip()
        if p and (wt / p if not os.path.isabs(p) else Path(p)).exists():
            return True
    return False


def _conflicted(wt: Path) -> list:
    r = git(["diff", "--name-only", "--diff-filter=U", "-z"], cwd=wt)
    return [p for p in r.stdout.split("\0") if p]


def _stage_blob(wt: Path, n: int, path: str):
    r = subprocess.run(["git", "show", f":{n}:{path}"], cwd=wt, capture_output=True)
    return r.stdout if r.returncode == 0 else None


# issue #30: deferred-work.md is append-only per FU, not per file. A lane that adds
# a history line to the ledger's last FU and a sprint branch that appended a new
# section both insert at the end of the file; a line-level union then puts the
# lane's history line under the sprint branch's last FU. The ledger is therefore
# merged FU by FU: the union keeps the layout and every non-FU line, then each FU
# block is replaced by the 3-way merge of that one block. After the rebase the
# same per-FU rule checks the result (it also catches a clean git merge that
# placed a line wrongly) and holds the lane on any mismatch.
_FU_HEAD_RE = re.compile(r"^- \*\*(FU-[^*\s]+)\*\*")


def _fu_segments(text: str) -> list:
    """Split a ledger into ['text', None, lines] / ['fu', id, lines] segments. A FU
    block is its head line plus the indented and blank lines after it; trailing
    blank lines belong to the text that follows, not to the block."""
    segs, cur = [], None
    for ln in text.splitlines(keepends=True):
        m = _FU_HEAD_RE.match(ln)
        if m:
            cur = ["fu", m.group(1), [ln]]
            segs.append(cur)
        elif cur is not None and (not ln.strip() or ln[:1] in (" ", "\t")):
            cur[2].append(ln)
        else:
            cur = None
            if segs and segs[-1][0] == "text":
                segs[-1][2].append(ln)
            else:
                segs.append(["text", None, [ln]])
    out = []
    for kind, fid, lines in segs:
        if kind == "fu":
            k = len(lines)
            while k > 1 and not lines[k - 1].strip():
                k -= 1
            out.append(["fu", fid, lines[:k]])
            if lines[k:]:
                out.append(["text", None, lines[k:]])
        else:
            out.append([kind, fid, lines])
    return out


def _fu_blocks(text: str) -> tuple[dict, set]:
    """FU id → block lines (without line endings), and the ids that occur twice."""
    blocks, dups = {}, set()
    for kind, fid, lines in _fu_segments(text):
        if kind != "fu":
            continue
        if fid in blocks:
            dups.add(fid)
        blocks[fid] = tuple(ln.rstrip("\r\n") for ln in lines)
    return blocks, dups


def _merge_file(base: bytes, ours: bytes, theirs: bytes, union: bool = False) -> tuple[bytes, int]:
    with tempfile.TemporaryDirectory() as td:
        paths = []
        for nm, data in (("ours", ours), ("base", base), ("theirs", theirs)):
            p = Path(td) / nm
            p.write_bytes(data)
            paths.append(str(p))
        mr = subprocess.run(["git", "merge-file", "-p", *(["--union"] if union else []), *paths],
                            capture_output=True)
    if mr.returncode < 0 or mr.returncode > 127:
        # an error, not a conflict count: its stdout may be empty or cut short
        # (e.g. the temp dir hit a full disk) and must never become the ledger
        raise RuntimeError(f"git merge-file 出错（exit={mr.returncode}）：{mr.stderr.decode('utf-8', 'replace').strip()[:300]}")
    return mr.stdout, mr.returncode


def _merge_fu_block(b, o, t):
    """3-way merge of one FU block (tuples of lines, None = absent).
    Returns (merged lines or None, clean)."""
    if o == t:
        return o, True
    if b == o:
        return t, True
    if b == t:
        return o, True
    if o is None or t is None:  # one side dropped it, the other changed it
        return (t if o is None else o), False

    def enc(x):
        return "".join(ln + "\n" for ln in (x or ())).encode()
    out, rc = _merge_file(enc(b), enc(o), enc(t))
    if rc != 0:
        out, _ = _merge_file(enc(b), enc(o), enc(t), union=True)
    return tuple(out.decode().splitlines()), rc == 0


def _merge_ledger(base: bytes, ours: bytes, theirs: bytes) -> tuple[bytes, str]:
    """Merge deferred-work.md FU by FU (see the comment above _FU_HEAD_RE).
    Returns (content, how) — how is 'per-FU' or, when the ledger cannot be keyed
    by FU id (not UTF-8, an id that occurs twice), 'union' (plain line union)."""
    union, _ = _merge_file(base, ours, theirs, union=True)
    try:
        bt, ot, tt, ut = (x.decode() for x in (base, ours, theirs, union))
    except UnicodeDecodeError:
        return union, "union"
    (bb, d1), (ob, d2), (tb, d3) = _fu_blocks(bt), _fu_blocks(ot), _fu_blocks(tt)
    if d1 or d2 or d3:
        return union, "union"
    out, seen = [], set()
    for kind, fid, lines in _fu_segments(ut):
        if kind != "fu":
            out.extend(lines)
            continue
        if fid in seen:  # both sides changed the head line: the union wrote it twice
            continue
        seen.add(fid)
        merged, _clean = _merge_fu_block(bb.get(fid), ob.get(fid), tb.get(fid))
        if merged is not None:
            out.extend(ln + "\n" for ln in merged)
    return "".join(out).encode(), "per-FU"


def _ledger_mismatches(base: bytes, lane: bytes, sprint: bytes, result: bytes) -> list:
    """FU ids whose block in `result` (the rebased lane) is not what the lane and
    the sprint branch each made of it: a FU only the lane changed must equal the
    lane's version, a FU the lane did not change must equal the sprint branch's.
    A FU both changed must equal their clean 3-way merge; when that conflicts,
    every line either side added must be there and nothing from elsewhere."""
    try:
        (bb, d1), (lb, d2), (sb, d3), (rb, d4) = (_fu_blocks(x.decode()) for x in (base, lane, sprint, result))
    except UnicodeDecodeError:
        return []
    bad = sorted(d4 - d1 - d2 - d3)
    skip = d1 | d2 | d3 | d4
    for fid in sorted(set(bb) | set(lb) | set(sb) | set(rb)):
        if fid in skip:
            continue
        b, l, s, r = bb.get(fid), lb.get(fid), sb.get(fid), rb.get(fid)
        if b == l or l == s:
            exp = s
        elif b == s:
            exp = l
        else:
            exp, clean = _merge_fu_block(b, s, l)
            if not clean:
                have, was = set(r or ()), set(b or ())
                added = (set(l or ()) - was) | (set(s or ()) - was)
                if r is None or not added <= have or not have <= was | set(l or ()) | set(s or ()):
                    bad.append(fid)
                continue
        if r != exp:
            bad.append(fid)
    return bad


def _blob_at(ctx, rev: str, path: str) -> bytes:
    r = subprocess.run(["git", "show", f"{rev}:{path}"], cwd=ctx.root, capture_output=True)
    return r.stdout if r.returncode == 0 else b""


def _check_ledger(ctx, lane, wt: Path):
    """After a rebase: every FU in deferred-work.md still carries what the lane and
    the sprint branch wrote under it (issue #30); otherwise hold the lane."""
    src, onto = lane.get("rebase_from"), lane.get("onto")
    if not (lane.get("rebased") and src and onto):
        return
    head = git(["rev-parse", lane["branch"]], cwd=ctx.root).stdout.strip()
    if lane.get("ledger_hold_head") and lane["ledger_hold_head"] != head:
        # the person committed a fix after the hold: their ledger is the answer
        lane.setdefault("notes", []).append(f"ledger check skipped: lane changed after the hold ({head[:12]})")
        lane.pop("ledger_hold_head", None)
        ctx.save_lane(lane)
        return
    base = git(["merge-base", src, onto], cwd=ctx.root).stdout.strip()
    if not base:
        return
    path = ctx.artifacts_rel().rstrip("/") + "/" + LEDGER_UNION[0]
    bad = _ledger_mismatches(*(_blob_at(ctx, rev, path) for rev in (base, src, onto, head)))
    if not bad:
        lane.pop("ledger_hold_head", None)
        return
    lane["ledger_hold_head"] = head
    shown = "、".join(bad[:10]) + (f" 等 {len(bad)} 条" if len(bad) > 10 else "")
    _hold(ctx, lane, "ledger",
          f"合流 rebase 后 {path} 里这些 FU 的内容和 lane、sprint 分支各自写的对不上：{shown}；sprint 分支未改动",
          f"WORKTREE={wt}", f"LEDGER={path}", *[f"LEDGER_FU={f}" for f in bad],
          f"LANE_VERSION={src}", f"SPRINT_VERSION={onto}")


# issue #36: projects that pull an upstream repository in as a git submodule and
# commit each story's changes inside it too. Every lane moves the gitlink (and a
# manifest file that records the submodule commit), so they conflict on every
# merge. For a submodule listed in parallel.yaml `submodules`, integrate resolves
# that itself: it merges the two submodule commits (sprint side first, like
# `merge --no-ff <lane branch>` on top of the sprint branch's gitlink) without a
# checkout, points the gitlink at the merge, rewrites the old commit ids in the
# manifest files, and moves the lane's own submodule branch forward to the merge
# (fast-forward only). The submodule mainline branch is moved forward only after
# the ff into the sprint branch, together with `git submodule update`.

def _is_repo_root(p: Path) -> bool:
    if not p.is_dir():
        return False
    r = git(["rev-parse", "--show-toplevel"], cwd=p)
    try:
        return r.returncode == 0 and Path(r.stdout.strip()).resolve() == p.resolve()
    except OSError:
        return False


# issue #40: git 2.38.1+ refuses the file transport inside submodule commands
# (protocol.file.allow=user), so `git submodule update` fails for a submodule
# whose url is a local path. Every command here that takes submodule objects
# from a local path carries this; the user's git config is never changed.
SUB_FILE = ["-c", "protocol.file.allow=always"]


def _sub_opt(ctx, path: str, name: str) -> str:
    """issue #41: per-submodule option (branch / push / branch_prefix)."""
    return ((ctx.config.get("submodule_opts") or {}).get(path) or {}).get(name) or ""


def _sub_prefix(ctx, path: str) -> str:
    """Branch prefix of the lane branches in this submodule: its own
    `branch_prefix`, else the lane branch prefix."""
    return _sub_opt(ctx, path, "branch_prefix") or str(ctx.config.get("branch_prefix") or "story/")


def _gitlink_at(repo: Path, rev: str, path: str) -> str:
    """The submodule commit `path` points at in `rev` ('' when it is no gitlink)."""
    ent = git(["ls-tree", "-z", rev, "--", path], cwd=repo).stdout.split("\0")[0]
    meta, _, p = ent.partition("\t")
    parts = meta.split()
    return parts[2] if len(parts) >= 3 and parts[0] == "160000" and p == path else ""


def _gitmodules_paths(root: Path) -> dict:
    """{path: name} of the submodules declared in `root`/.gitmodules."""
    if not (root / ".gitmodules").is_file():
        return {}
    r = git(["config", "-f", ".gitmodules", "--get-regexp", r"^submodule\..*\.path$"], cwd=root)
    out = {}
    for ln in r.stdout.splitlines():
        k, _, p = ln.partition(" ")
        if k.startswith("submodule.") and k.endswith(".path") and p.strip():
            out[p.strip().rstrip("/")] = k[len("submodule."):-len(".path")]
    return out


def _stale_submodules(ctx) -> list:
    """[(path, checkout, gitlink)]: submodules checked out in the main worktree
    whose HEAD is not the commit the index points at (` M <path>` in git status)."""
    out = []
    for ent in git(["ls-files", "--stage", "-z"], cwd=ctx.root).stdout.split("\0"):
        meta, _, path = ent.partition("\t")
        parts = meta.split()
        if len(parts) < 3 or parts[0] != "160000" or parts[2] != "0" or not _is_repo_root(ctx.root / path):
            continue
        cur = git(["rev-parse", "-q", "--verify", "HEAD"], cwd=ctx.root / path).stdout.strip()
        if cur != parts[1]:
            out.append((path, cur, parts[1]))
    return out


def _sub_warn(lane, path: str, kind: str, text: str):
    """issue #40: a submodule step that failed after the ff is printed and kept
    on the lane, so tick (`submodule_warn`, `attention`) and the board show it.
    kind: update / mainline / push."""
    print(f"WARN={text}")
    if lane is None:
        return
    ws = [w for w in lane.get("submodule_warn") or [] if (w.get("path"), w.get("kind")) != (path, kind)]
    ws.append({"path": path, "kind": kind, "text": text, "at": now_iso()})
    lane["submodule_warn"] = ws


def _sub_warn_clear(ctx, path: str, kinds, lane=None):
    """The step succeeded later: drop the warnings of these kinds for `path`, from
    `lane` (in memory, saved by the caller) and from merged / done lanes on disk."""
    def drop(l):
        ws = l.get("submodule_warn") or []
        keep = [w for w in ws if not (w.get("path") == path and w.get("kind") in kinds)]
        if len(keep) == len(ws):
            return False
        if keep:
            l["submodule_warn"] = keep
        else:
            l.pop("submodule_warn", None)
        return True
    if lane is not None:
        drop(lane)
    for k, l in ctx.all_lanes().items():
        if (lane is None or k != lane.get("key")) and l.get("phase") in ("merged", "done") and drop(l):
            ctx.save_lane(l)


def _submodule_warnings(ctx, lanes: dict) -> list:
    """For tick and the board. An `update` warning whose checkout has been fixed
    since (by hand or by `submodule-update`) is no longer shown."""
    stale = {p for p, _c, _g in _stale_submodules(ctx)} if any(
        w.get("kind") == "update" for l in lanes.values() for w in l.get("submodule_warn") or []) else set()
    out = []
    for k, l in sorted(lanes.items()):
        if l.get("phase") == "abandoned":
            continue
        for w in l.get("submodule_warn") or []:
            if w.get("kind") == "update" and w.get("path") not in stale:
                continue
            out.append({"key": k, "path": w.get("path"), "kind": w.get("kind"), "text": w.get("text"),
                        "at": w.get("at")})
    return out


def _has_commit(repo: Path, sha: str) -> bool:
    return bool(sha) and git(["cat-file", "-e", f"{sha}^{{commit}}"], cwd=repo).returncode == 0


def _sub_anc(repo: Path, a: str, b: str) -> bool:
    return git(["merge-base", "--is-ancestor", a, b], cwd=repo).returncode == 0


@contextmanager
def _borrowed_refs(repo: Path, other: Path, need=()):
    """When `repo` lacks any of the `need` commits: fetch every branch and HEAD of
    `other` into temporary refs of `repo` (the objects stay after the refs go)."""
    ns = f"refs/super-harness-tmp/{os.getpid()}"
    if other != repo and _is_repo_root(other) and any(not _has_commit(repo, s) for s in need if s):
        git([*SUB_FILE, "fetch", "-q", "--no-tags", str(other), f"+refs/heads/*:{ns}/heads/*", f"+HEAD:{ns}/HEAD"],
            cwd=repo)
    try:
        yield
    finally:
        r = git(["for-each-ref", "--format=%(refname)", ns], cwd=repo)
        for ref in r.stdout.split():
            git(["update-ref", "-d", ref], cwd=repo)


def _unmerged_gitlink(wt: Path, path: str) -> dict:
    r = git(["ls-files", "-u", "-z", "--", path], cwd=wt)
    out = {}
    for ent in r.stdout.split("\0"):
        meta, _, p = ent.partition("\t")
        parts = meta.split()
        if len(parts) == 3 and parts[0] == "160000" and p == path:
            out[int(parts[2])] = parts[1]
    return out


def _submodule_repo(ctx, wt: Path, path: str):
    """Where the merge objects are written: the main worktree's checkout of the
    submodule (the shared one), else the lane's."""
    for repo in (ctx.root / path, wt / path):
        if _is_repo_root(repo):
            return repo
    return None


def _merge_submodule(ctx, lane, wt: Path, path: str, ours: str, theirs: str):
    """Returns (merged sha or None, why)."""
    repo = _submodule_repo(ctx, wt, path)
    if repo is None:
        return None, "主 worktree 和 lane 里都没有检出这个子模块"
    with _borrowed_refs(repo, wt / path if repo != wt / path else ctx.root / path, (ours, theirs)):
        miss = [s for s in (ours, theirs) if not _has_commit(repo, s)]
        if miss:
            return None, f"子模块里找不到提交 {miss[0][:12]}"
        if _sub_anc(repo, ours, theirs):
            return theirs, "lane 的子模块提交已经包含 sprint 分支的"
        if _sub_anc(repo, theirs, ours):
            return ours, "sprint 分支的子模块提交已经包含 lane 的"
        r = git(["merge-tree", "--write-tree", "--name-only", "--no-messages", ours, theirs], cwd=repo)
        if r.returncode == 1:
            files = [ln for ln in r.stdout.splitlines()[1:] if ln.strip()][:6]
            return None, f"子模块里两边改了同一处代码：{', '.join(files)}"
        if r.returncode != 0 or not r.stdout.split():
            return None, f"git merge-tree 失败（需要 git 2.38 以上）：{(r.stderr or r.stdout).strip()[:200]}"
        tree = r.stdout.split()[0]
        target = (ctx.config.get("submodules") or {}).get(path) or "sprint"
        c = git(["commit-tree", tree, "-p", ours, "-p", theirs, "-m",
                 f"Merge {lane['key']} into {target} (super-harness integrate)"], cwd=repo)
        if c.returncode != 0 or not c.stdout.strip():
            return None, f"git commit-tree 失败：{c.stderr.strip()[:200]}"
        return c.stdout.strip(), "两边各有新提交，在子模块里合并"


def _move_lane_submodule(ctx, lane, wt: Path, path: str, merged: str):
    """The lane's submodule checkout follows the gitlink; its branch moves forward
    to the merge (fast-forward only)."""
    sub = wt / path
    if not _is_repo_root(sub):
        return
    if git(["status", "--porcelain"], cwd=sub).stdout.strip():
        print(f"WARN=lane 里的子模块 {path} 有没提交的改动，没有切到合并结果 {merged[:12]}")
        return
    if not _has_commit(sub, merged):
        src = _submodule_repo(ctx, wt, path)
        if src and src != sub:
            ref = f"refs/super-harness-tmp/{os.getpid()}/merged"
            git(["update-ref", ref, merged], cwd=src)
            git([*SUB_FILE, "fetch", "-q", "--no-tags", str(src), f"+{ref}:{ref}"], cwd=sub)
            git(["update-ref", "-d", ref], cwd=src)
            git(["update-ref", "-d", ref], cwd=sub)
    branches = lane.setdefault("submodule_branches", {})
    br = branches.get(path) or git(["symbolic-ref", "--short", "-q", "HEAD"], cwd=sub).stdout.strip()
    if br:
        branches[path] = br
    cur = git(["symbolic-ref", "--short", "-q", "HEAD"], cwd=sub).stdout.strip()
    if br and git(["rev-parse", "--verify", "-q", f"refs/heads/{br}"], cwd=sub).stdout.strip() \
            and _sub_anc(sub, f"refs/heads/{br}", merged):
        if cur == br:
            git(["merge", "-q", "--ff-only", merged], cwd=sub)
        else:
            git(["update-ref", f"refs/heads/{br}", merged], cwd=sub)
            git(["checkout", "-q", br], cwd=sub)
    else:
        git(["checkout", "-q", "--detach", merged], cwd=sub)


_HEX_RE = re.compile(rb"\b[0-9a-f]{7,40}\b")


def _swap_ids(data: bytes, olds, merged: str) -> bytes:
    olds = [o for o in olds if o]

    def rep(m):
        tok = m.group(0).decode()
        return merged[:len(tok)].encode() if any(o.startswith(tok) for o in olds) else m.group(0)
    return _HEX_RE.sub(rep, data)


def _fix_manifest(ctx, lane, wt: Path, mf: str, path: str, olds, merged: str) -> bool:
    """Point a manifest file at the merged submodule commit. False = left for the
    merge-fix agent (still conflicted, or the command failed)."""
    cmd = str(ctx.config.get("submodule_manifest_command") or "").strip()
    conflicted = mf in _conflicted(wt)
    if conflicted:
        base, ours, theirs = (_stage_blob(wt, n, mf) or b"" for n in (1, 2, 3))
        if cmd:
            write_atomic(wt / mf, ours)   # the sprint branch's version; the command points it at the merge
        else:
            out, n = _merge_file(*(_swap_ids(b, olds, merged) for b in (base, ours, theirs)))
            if n:
                return False
            write_atomic(wt / mf, out)
    if cmd:
        env = dict(os.environ, SUPERH_KEY=lane["key"], SUPERH_WORKTREE=str(wt), SUPERH_MAIN_ROOT=str(ctx.root),
                   SUPERH_SUBMODULE_PATH=path, SUPERH_SUBMODULE_COMMIT=merged,
                   SUPERH_SUBMODULE_OLD=" ".join(o for o in olds if o), SUPERH_MANIFEST=mf)
        r = run_group(["sh", "-c", cmd], cwd=wt, env=env, timeout=int(ctx.config.get("hook_timeout_sec") or 1800),
                      on_start=_record_child(ctx, lane))
        if r["timed_out"] or r["rc"] != 0:
            print(f"WARN=submodule_manifest_command 没有成功（{'超时' if r['timed_out'] else 'exit=' + str(r['rc'])}），"
                  f"{mf} 交给合流冲突子 agent：{(r['out'] + r['err']).strip()[-200:]}")
            if conflicted:
                git(["checkout", "-q", "--merge", "--", mf], cwd=wt)
            return False
    elif not conflicted and (wt / mf).is_file():
        data = (wt / mf).read_bytes()
        new = _swap_ids(data, olds, merged)
        if new == data:
            return True
        write_atomic(wt / mf, new)
    if not (wt / mf).is_file():
        return not conflicted
    if b"<<<<<<< " in (wt / mf).read_bytes():
        return False
    git(["add", "--", mf], cwd=wt)
    return True


def _resolve_submodules(ctx, lane, wt: Path, conflicted: list):
    """Returns (resolved descriptions, paths handled — resolved or not)."""
    subs = ctx.config.get("submodules") or {}
    manifests = ctx.config.get("submodule_manifests") or {}
    resolved, handled, left = [], set(), []
    for path in [f for f in conflicted if f in subs]:
        st = _unmerged_gitlink(wt, path)
        ours, theirs = st.get(2), st.get(3)
        if not ours or not theirs:
            continue
        merged, why = _merge_submodule(ctx, lane, wt, path, ours, theirs)
        if not merged:
            lane.setdefault("notes", []).append(f"submodule {path} left for the merge-fix agent: {why}")
            print(f"SUBMODULE_CONFLICT={path} {why}")
            continue
        r = git(["update-index", "--cacheinfo", f"160000,{merged},{path}"], cwd=wt)
        if r.returncode != 0:
            print(f"SUBMODULE_CONFLICT={path} git update-index 失败：{r.stderr.strip()[:200]}")
            continue
        handled.add(path)
        _move_lane_submodule(ctx, lane, wt, path, merged)
        lane.setdefault("submodule_merges", []).append(
            {"path": path, "ours": ours, "theirs": theirs, "merged": merged, "onto": lane.get("onto"), "at": now_iso()})
        resolved.append(f"{path} (子模块指针合并为 {merged[:12]}：{why})")
        print(f"SUBMODULE_MERGED={path} {ours[:12]} + {theirs[:12]} → {merged[:12]}")
        for mf in manifests.get(path, []):
            if _fix_manifest(ctx, lane, wt, mf, path, [st.get(1), ours, theirs], merged):
                if mf in conflicted:
                    handled.add(mf)
                    resolved.append(f"{mf} (兼容清单改成 {merged[:12]})")
            else:
                left.append(mf)
    return resolved, handled - set(left)


def _after_ff_submodules(ctx, lane, old_head: str, new_head: str):
    """After the ff into the sprint branch: the submodule mainline moves forward to
    the new gitlink, and the main worktree's checkout follows it."""
    if not old_head or old_head == new_head:
        return
    # `:<old mode> <new mode> <old sha> <new sha> <status>\0<path>\0` per changed entry
    r = git(["diff", "--raw", "--no-abbrev", "--no-renames", "-z", old_head, new_head], cwd=ctx.root)
    fields = r.stdout.split("\0")
    moved = {}
    for meta, path in zip(fields[0::2], fields[1::2]):
        parts = meta.lstrip(":").split()
        if len(parts) >= 4 and parts[1] == "160000" and path:
            moved[path] = parts[3]
    subs = ctx.config.get("submodules") or {}
    wt = Path(lane.get("worktree", ""))
    for path, sha in sorted(moved.items()):
        repo = ctx.root / path
        if not _is_repo_root(repo):
            continue   # not checked out in the main worktree: nothing to update
        main_br = subs.get(path)
        # the lane's commits (and its clone's refs) are borrowed for both steps, so
        # `submodule update` never has to fetch a commit only the lane has
        with _borrowed_refs(repo, wt / path, (sha,)):
            if main_br:
                _advance_mainline(ctx, lane, repo, path, main_br, sha)
            r = git([*SUB_FILE, "submodule", "update", "--", path], cwd=ctx.root)
        if r.returncode == 0:
            print(f"SUBMODULE_UPDATED={path} {sha[:12]}")
            _sub_warn_clear(ctx, path, ("update",), lane)
        else:
            _sub_warn(lane, path, "update",
                      f"git submodule update -- {path} 失败，主 worktree 的子模块检出和 sprint 分支对不上："
                      f"{(r.stderr or r.stdout).strip()[:300]}")
            print(f"HINT=修好原因后执行 {SH_CMD} submodule-update；postmerge 在这之前给出 NEXT=submodule-update")
    ctx.save_lane(lane)


def _ff_branch(repo: Path, br: str, sha: str):
    """Fast-forward branch `br` of a submodule repository to `sha`, never forced.
    Returns (state, detail): same / ok / diverged / failed."""
    tip = git(["rev-parse", "--verify", "-q", f"refs/heads/{br}"], cwd=repo).stdout.strip()
    if tip == sha:
        return "same", tip
    if tip and not _sub_anc(repo, tip, sha):
        return "diverged", tip
    cur = git(["symbolic-ref", "--short", "-q", "HEAD"], cwd=repo).stdout.strip()
    if cur == br:
        r = git(["merge", "-q", "--ff-only", sha], cwd=repo)
    else:
        r = git(["update-ref", f"refs/heads/{br}", sha] + ([tip] if tip else []), cwd=repo)
    return ("ok", tip) if r.returncode == 0 else ("failed", (r.stderr or r.stdout).strip()[:200])


def _push_mainline(ctx, repo: Path, path: str, br: str, sha: str):
    """issue #41: `submodules.<path>.push: <remote>` → push the mainline there,
    fast-forward only. Returns None when not configured, else (ok, detail)."""
    remote = _sub_opt(ctx, path, "push")
    if not remote:
        return None
    r = git([*SUB_FILE, "push", "--porcelain", remote, f"{sha}:refs/heads/{br}"], cwd=repo)
    return r.returncode == 0, (r.stderr or r.stdout).strip()[-300:]


def _local_ff(ctx, repo: Path, path: str, br: str, sha: str):
    """issue #55: `submodules.<path>.advance: {mode: local-ff, repo, branch}` — bring a
    non-bare repository on this machine, with <branch> checked out, to the new mainline:
    fetch from the submodule, merge --ff-only. Never forced, nothing pushed. None when not
    configured, else (ok, what happened / which check failed)."""
    mode = _sub_opt(ctx, path, "advance_mode")
    if not mode:
        return None
    if mode != "local-ff":
        return False, f"advance.mode 只支持 local-ff，现在是 {mode!r}"
    tgt = _sub_opt(ctx, path, "advance_branch")
    raw = _sub_opt(ctx, path, "advance_repo")
    if not raw:
        return False, "advance 没有写 repo"
    dst = Path(raw).expanduser()
    dst = dst if dst.is_absolute() else (ctx.root / dst).resolve()
    if not dst.is_dir() or git(["rev-parse", "--is-inside-work-tree"], cwd=dst).stdout.strip() != "true":
        return False, f"{dst} 不是检出着工作区的 git 仓库"
    if git(["rev-parse", "--verify", "-q", f"refs/heads/{br}"], cwd=repo).stdout.strip() != sha:
        return False, f"子模块的 {br} 不在 {sha[:12]} 上"
    cur = git(["symbolic-ref", "--short", "-q", "HEAD"], cwd=dst).stdout.strip()
    if cur != tgt:
        return False, f"{dst} 当前分支是 {cur or '（游离 HEAD）'}，不是 {tgt}"
    old = git(["rev-parse", "HEAD"], cwd=dst).stdout.strip()
    if old == sha:
        return True, f"{dst} {tgt} 已经在 {sha[:12]}"
    f = git([*SUB_FILE, "fetch", "-q", "--no-tags", str(repo), f"refs/heads/{br}"], cwd=dst)
    if f.returncode != 0:
        return False, f"在 {dst} 里 fetch 子模块失败：{(f.stderr or f.stdout).strip()[:200]}"
    if git(["merge-base", "--is-ancestor", old, sha], cwd=dst).returncode != 0:
        return False, f"{dst} 的 {tgt}（{old[:12]}）不是 {sha[:12]} 的祖先，不能快进"
    m = git(["merge", "-q", "--ff-only", sha], cwd=dst)
    if m.returncode != 0:
        return False, f"{dst} 快进失败（工作区里有改动？）：{(m.stderr or m.stdout).strip()[:300]}"
    return True, f"{dst} {tgt} {old[:12]} → {sha[:12]}"


def _advance_mainline(ctx, lane, repo: Path, path: str, br: str, sha: str) -> bool:
    """Move the submodule mainline forward to the new gitlink, then push it when
    `push` is set. Failures are warnings on the lane (issue #40/#41), never a halt:
    the sprint branch already holds the merge."""
    if not _has_commit(repo, sha):
        _sub_warn(lane, path, "mainline", f"子模块 {path} 里没有提交 {sha[:12]}，主线 {br} 没有前移")
        return False
    state, detail = _ff_branch(repo, br, sha)
    if state == "diverged":
        _sub_warn(lane, path, "mainline", f"子模块 {path} 的 {br}（{detail[:12]}）不是 {sha[:12]} 的祖先，不能快进，没有动它")
        return False
    if state == "failed":
        _sub_warn(lane, path, "mainline", f"子模块 {path} 的 {br} 没能快进到 {sha[:12]}：{detail}")
        return False
    if state == "ok":
        print(f"SUBMODULE_MAINLINE={path} {br} → {sha[:12]}")
    _sub_warn_clear(ctx, path, ("mainline",), lane)
    loc = _local_ff(ctx, repo, path, br, sha)
    if loc and loc[0]:
        print(f"SUBMODULE_LOCAL_FF={path} {loc[1]}")
        _sub_warn_clear(ctx, path, ("local-ff",), lane)
    elif loc:
        _sub_warn(lane, path, "local-ff", f"子模块 {path} 的 {br} 没能快进到本机仓库（只快进、不 force）：{loc[1]}")
    pushed = _push_mainline(ctx, repo, path, br, sha)
    if pushed is None:
        return not loc or loc[0]
    remote = _sub_opt(ctx, path, "push")
    if pushed[0]:
        print(f"SUBMODULE_PUSHED={path} {remote}/{br} → {sha[:12]}")
        _sub_warn_clear(ctx, path, ("push",), lane)
        return True
    _sub_warn(lane, path, "push", f"子模块 {path} 的 {br} 没能推到 {remote}（只快进、不 force）：{pushed[1]}")
    return False


def _submodule_check(ctx, lane, wt: Path):
    """After a rebase where integrate merged a submodule itself: the project's check."""
    cmd = str(ctx.config.get("submodule_check_command") or "").strip()
    onto = lane.get("onto")
    if not cmd or not any(m.get("onto") == onto for m in lane.get("submodule_merges") or []):
        return
    env = dict(os.environ, SUPERH_KEY=lane["key"], SUPERH_WORKTREE=str(wt), SUPERH_MAIN_ROOT=str(ctx.root))
    r = run_group(["sh", "-c", cmd], cwd=wt, env=env, timeout=int(ctx.config.get("hook_timeout_sec") or 1800),
                  on_start=_record_child(ctx, lane))
    if r["timed_out"] or r["rc"] != 0:
        _hold(ctx, lane, "submodule",
              f"子模块自动合并之后 submodule_check_command 没通过（{'超时' if r['timed_out'] else 'exit=' + str(r['rc'])}）；"
              "sprint 分支未改动", f"WORKTREE={wt}", "SUBMODULE_CHECK<<", (r["out"] + r["err"]).strip()[-3000:], ">>")
    print("SUBMODULE_CHECK=ok")


def _submodule_branch_candidates(ctx, lane) -> dict:
    """{submodule path: {branch names}} the lane may have left in the submodule."""
    out = {}
    wt = Path(lane.get("worktree", ""))
    for path in ctx.config.get("submodules") or {}:
        names = {lane.get("branch")} if lane.get("branch") else set()
        names.add(_sub_prefix(ctx, path) + lane["key"])
        rec = (lane.get("submodule_branches") or {}).get(path)
        if rec:
            names.add(rec)
        if _is_repo_root(wt / path):
            cur = git(["symbolic-ref", "--short", "-q", "HEAD"], cwd=wt / path).stdout.strip()
            if cur:
                names.add(cur)
        out[path] = names
    return out


def _merged_into_mainline(ctx, repo: Path, path: str, sha: str, remote: str = "") -> bool:
    main_br = (ctx.config.get("submodules") or {}).get(path)
    targets = []
    if main_br:
        targets.append(f"refs/heads/{main_br}")
        if remote:
            targets.append(f"refs/remotes/{remote}/{main_br}")
    gl = git(["ls-tree", "-z", ctx.sprint_branch(), "--", path], cwd=ctx.root).stdout.split("\0")[0].split()
    if len(gl) >= 3 and gl[0] == "160000":
        targets.append(gl[2])
    return any(git(["rev-parse", "--verify", "-q", t], cwd=repo).returncode == 0 and _sub_anc(repo, sha, t)
               for t in targets)


def _delete_submodule_branches(ctx, lane, cands: dict):
    left = []
    for path, names in sorted(cands.items()):
        repo = ctx.root / path
        if not _is_repo_root(repo):
            continue
        git(["worktree", "prune"], cwd=repo)
        cur = git(["symbolic-ref", "--short", "-q", "HEAD"], cwd=repo).stdout.strip()
        main_br = (ctx.config.get("submodules") or {}).get(path)
        for br in sorted(n for n in names if n and n not in (cur, main_br)):
            sha = git(["rev-parse", "--verify", "-q", f"refs/heads/{br}"], cwd=repo).stdout.strip()
            if not sha:
                continue
            if _merged_into_mainline(ctx, repo, path, sha):
                r = git(["branch", "-D", br], cwd=repo)
                if r.returncode == 0:
                    print(f"SUBMODULE_BRANCH_DELETED={path} {br}")
                    continue
                print(f"WARN=子模块 {path} 的分支 {br} 删除失败：{r.stderr.strip()[:200]}")
            else:
                print(f"WARN=子模块 {path} 的分支 {br}（{sha[:12]}）还没并入 {main_br or 'sprint 分支的子模块指针'}，没有删")
            left.append(f"{path}:{br}")
    if left:
        lane["submodule_leftover"] = left
    else:
        lane.pop("submodule_leftover", None)


def cmd_submodule_branches(ctx, a):
    """List (and with --prune delete) lane branches left in the configured
    submodules whose commits are already in the submodule mainline. Branches on
    the submodule's remotes (`refs/remotes/<remote>/<prefix>*`, issue #41) are
    listed too and deleted only with --prune --remote."""
    subs = ctx.config.get("submodules") or {}
    if not subs:
        print("STATUS=skip")
        print("REASON=parallel.yaml 没有配 submodules")
        return 0
    if a.prune:
        check_lock(ctx, "不能在这里执行 submodule-branches --prune")
    if a.remote and not a.prune:
        die("--remote 只和 --prune 一起用（删远端分支）；只列出时远端分支本来就会列出")
    lanes = ctx.all_lanes()
    active = {k for k, l in lanes.items() if l.get("phase") not in ("done", "abandoned")}
    n_merged = n_kept = r_merged = r_kept = 0
    for path, main_br in sorted(subs.items()):
        prefix = _sub_prefix(ctx, path)
        repo = ctx.root / path
        if not _is_repo_root(repo):
            print(f"WARN=主 worktree 里没有检出子模块 {path}")
            continue
        git(["worktree", "prune"], cwd=repo)
        remotes = git(["remote"], cwd=repo).stdout.split()
        if a.fetch or (a.prune and a.remote):
            for rm in remotes:
                f = git([*SUB_FILE, "fetch", "-q", "--prune", rm], cwd=repo)
                if f.returncode != 0:
                    print(f"WARN=子模块 {path} fetch {rm} 失败，按本地已有的远程跟踪分支判断：{f.stderr.strip()[:200]}")
        # remote branches: <remote>/<prefix><key>
        for rm in remotes:
            r = git(["for-each-ref", "--format=%(refname) %(objectname)", f"refs/remotes/{rm}/"], cwd=repo)
            for ln in r.stdout.splitlines():
                ref, _, sha = ln.partition(" ")
                br = ref[len(f"refs/remotes/{rm}/"):]
                if not br.startswith(prefix) or br == main_br or br == "HEAD" or br[len(prefix):] in active:
                    continue
                if _merged_into_mainline(ctx, repo, path, sha, rm):
                    r_merged += 1
                    if a.prune and a.remote:
                        d = git([*SUB_FILE, "push", "-q", rm, "--delete", br], cwd=repo)
                        print(f"SUBMODULE_REMOTE_BRANCH_DELETED={path} {rm}/{br}" if d.returncode == 0
                              else f"WARN=子模块 {path} 的远端分支 {rm}/{br} 删除失败：{d.stderr.strip()[:200]}")
                    else:
                        print(f"REMOTE_MERGED={path} {rm}/{br}")
                else:
                    r_kept += 1
                    print(f"REMOTE_UNMERGED={path} {rm}/{br} {sha[:12]}")
        in_use = {ln[len("branch refs/heads/"):] for ln in git(["worktree", "list", "--porcelain"], cwd=repo).stdout.splitlines()
                  if ln.startswith("branch refs/heads/")}
        r = git(["for-each-ref", "--format=%(refname) %(objectname)", "refs/heads/"], cwd=repo)
        for ln in r.stdout.splitlines():
            ref, _, sha = ln.partition(" ")
            br = ref[len("refs/heads/"):]
            if not br.startswith(prefix):
                continue
            key = br[len(prefix):]
            if key in active or br == main_br:
                continue
            if br in in_use:
                print(f"IN_USE={path} {br}（还检出在某个 worktree 里，lane cleanup 之后再删）")
                continue
            if _merged_into_mainline(ctx, repo, path, sha):
                n_merged += 1
                if a.prune:
                    d = git(["branch", "-D", br], cwd=repo)
                    print(f"SUBMODULE_BRANCH_DELETED={path} {br}" if d.returncode == 0
                          else f"WARN=子模块 {path} 的分支 {br} 删除失败：{d.stderr.strip()[:200]}")
                else:
                    print(f"MERGED={path} {br}")
            else:
                n_kept += 1
                print(f"UNMERGED={path} {br} {sha[:12]}")
    print("STATUS=ok")
    print(f"MERGED_COUNT={n_merged}")
    print(f"UNMERGED_COUNT={n_kept}")
    print(f"REMOTE_MERGED_COUNT={r_merged}")
    print(f"REMOTE_UNMERGED_COUNT={r_kept}")
    if n_merged and not a.prune:
        print(f"HINT=已经并入主线的可以删：{SH_CMD} submodule-branches --prune")
    if r_merged and not (a.prune and a.remote):
        print(f"HINT=远端已经并入主线的分支要删时显式加 --remote：{SH_CMD} submodule-branches --prune --remote")
    return 0


def _submodule_config_warnings(ctx) -> list:
    """start-run / doctor (issue #40, #41): submodules the config doesn't cover."""
    decl = _gitmodules_paths(ctx.root)
    subs = ctx.config.get("submodules") or {}
    out = []
    if decl and not subs:
        out.append(f"仓库有子模块（{', '.join(sorted(decl))}），parallel.yaml 没配 submodules：合流时子模块指针冲突不会自动合并，"
                   "lane 不会从主 worktree 的子模块仓库初始化，子模块主线也没有步骤去前移（worker 只提交到本路分支）。"
                   "lane 要在子模块里提交的，写上 submodules: {<路径>: <主线分支>}")
    for name, glob_pat in (ctx.config.get("sequences") or {}).items():
        for p in sorted(decl):
            if glob_pat.startswith(p + "/") and p not in subs:
                out.append(f"sequences.{name}（{glob_pat}）在子模块 {p} 里，submodules 没有列出 {p}，撞号时不会顺延；"
                           f"把 {p} 加进 submodules")
    return out


def cmd_submodule_update(ctx, a):
    """issue #40: `git submodule update` again for the submodules whose checkout
    in the main worktree is not the commit the index points at (postmerge's
    NEXT=submodule-update). A commit only a lane has is borrowed from it first."""
    check_lock(ctx, "不能在这里执行 submodule-update")
    stale = _stale_submodules(ctx)
    lanes = ctx.all_lanes()
    bad = []
    for path, cur, want in stale:
        repo = ctx.root / path
        if git(["status", "--porcelain", "--untracked-files=no"], cwd=repo).stdout.strip():
            print(f"SUBMODULE_DIRTY={path}")
            bad.append(f"主 worktree 的子模块 {path} 里有没提交的改动，不能切到 {want[:12]}")
            continue
        src = next((Path(l["worktree"]) / path for l in lanes.values() if l.get("worktree")
                    and _is_repo_root(Path(l["worktree"]) / path) and _has_commit(Path(l["worktree"]) / path, want)),
                   repo)
        with _borrowed_refs(repo, src, (want,)):
            # the commit is here (borrowed or not): no fetch from the url at all
            extra = ["--no-fetch"] if _has_commit(repo, want) else []
            r = git([*SUB_FILE, "submodule", "update", *extra, "--", path], cwd=ctx.root)
        if r.returncode == 0:
            print(f"SUBMODULE_UPDATED={path} {(cur or 'none')[:12]} → {want[:12]}")
            _sub_warn_clear(ctx, path, ("update",))
        else:
            bad.append(f"git submodule update -- {path} 失败：{(r.stderr or r.stdout).strip()[:300]}")
    if bad:
        print("STATUS=halt")
        print("REASON=" + "；".join(bad))
        print(f"HINT=在主 worktree 里手工处理：git -C <子模块> fetch <有这个提交的仓库>，再 git -C <子模块> checkout --detach <指针>；"
              f"处理完重跑 {SH_CMD} postmerge <KEY>")
        return 1
    for l in lanes.values():   # nothing stale any more: old update warnings are moot
        for w in [w for w in l.get("submodule_warn") or [] if w.get("kind") == "update"]:
            _sub_warn_clear(ctx, w.get("path"), ("update",))
    print("STATUS=ok")
    print(f"SUBMODULE_STALE_COUNT={len(stale)}")
    return 0


def _sub_remote(repo: Path, br: str, push: str) -> str:
    """The remote whose <br> the mainline is checked against: `push`, else the
    branch's upstream remote, else origin when there is one."""
    if push:
        return push
    rm = git(["config", "--get", f"branch.{br}.remote"], cwd=repo).stdout.strip()
    if rm and rm != ".":
        return rm
    return "origin" if "origin" in git(["remote"], cwd=repo).stdout.split() else ""


def cmd_submodule_advance(ctx, a):
    """issue #41 (run-inline has no integrate): after B4 build-sync, move each
    configured submodule's mainline forward to the gitlink on the current branch,
    only if the gitlink descends from <remote>/<mainline>, then push it when
    `push` is set. Never forced."""
    subs = ctx.config.get("submodules") or {}
    if not subs:
        print("STATUS=skip")
        print("REASON=parallel.yaml 没有配 submodules")
        return 0
    check_lock(ctx, "不能在这里执行 submodule-advance")
    paths = a.path or sorted(subs)
    unknown = [p for p in paths if p.rstrip("/") not in subs]
    if unknown:
        die(f"parallel.yaml 的 submodules 里没有 {', '.join(unknown)}")
    halts, warns = [], []
    for path in (p.rstrip("/") for p in paths):
        br, repo = subs[path], ctx.root / path
        sha = _gitlink_at(ctx.root, "HEAD", path)
        if not sha:
            warns.append(f"HEAD 里 {path} 不是子模块指针，跳过")
            continue
        if not _is_repo_root(repo):
            warns.append(f"主 worktree 里没有检出子模块 {path}，跳过")
            continue
        if not _has_commit(repo, sha):
            halts.append(f"子模块 {path} 里没有指针指向的提交 {sha[:12]}（提交在别的克隆里？先把它取到主 worktree 的子模块）")
            continue
        remote = _sub_remote(repo, br, _sub_opt(ctx, path, "push"))
        if remote and not a.no_fetch:
            f = git([*SUB_FILE, "fetch", "-q", remote, f"+refs/heads/{br}:refs/remotes/{remote}/{br}"], cwd=repo)
            if f.returncode != 0 and "couldn't find remote ref" not in f.stderr:
                warns.append(f"子模块 {path} fetch {remote} 失败，按本地已有的 {remote}/{br} 判断：{f.stderr.strip()[:200]}")
        rtip = git(["rev-parse", "--verify", "-q", f"refs/remotes/{remote}/{br}"], cwd=repo).stdout.strip() \
            if remote else ""
        if rtip and not _sub_anc(repo, rtip, sha):
            halts.append(f"子模块 {path} 的指针 {sha[:12]} 不是 {remote}/{br}（{rtip[:12]}）的后代：主线上有这条指针没包含的提交。"
                         f"在子模块里把 {remote}/{br} 合进本 story 的提交，父仓库更新指针并提交后重跑")
            continue
        state, detail = _ff_branch(repo, br, sha)
        if state in ("diverged", "failed"):
            halts.append(f"子模块 {path} 的本地 {br}（{detail[:12]}）不是 {sha[:12]} 的祖先，不能快进" if state == "diverged"
                         else f"子模块 {path} 的 {br} 没能快进到 {sha[:12]}：{detail}")
            continue
        print(f"SUBMODULE_MAINLINE={path} {br} → {sha[:12]}" if state == "ok"
              else f"SUBMODULE_MAINLINE_SAME={path} {br} {sha[:12]}")
        _sub_warn_clear(ctx, path, ("mainline",))
        loc = _local_ff(ctx, repo, path, br, sha)
        if loc and loc[0]:
            print(f"SUBMODULE_LOCAL_FF={path} {loc[1]}")
            _sub_warn_clear(ctx, path, ("local-ff",))
        elif loc:
            halts.append(f"子模块 {path} 的 {br} 没能快进到本机仓库：{loc[1]}")
        pushed = _push_mainline(ctx, repo, path, br, sha)
        if pushed is not None:
            if pushed[0]:
                print(f"SUBMODULE_PUSHED={path} {remote}/{br} → {sha[:12]}")
                _sub_warn_clear(ctx, path, ("push",))
            else:
                warns.append(f"子模块 {path} 的 {br} 没能推到 {remote}（只快进、不 force）：{pushed[1]}")
    for w in warns:
        print(f"WARN={w}")
    if halts:
        print("STATUS=halt")
        for h in halts:
            print(f"REASON={h}")
        return 1
    print("STATUS=warn" if warns else "STATUS=ok")
    return 0


def _resolve_ticket_files(ctx, lane, wt: Path, conflicted) -> tuple[list, set]:
    """BMad 7.x: a build may leave a one-line note on a later ticket of its epic
    (`tickets.py note`). Two lanes doing that conflict in tickets.toml or in the story
    file. When the note is all this lane changed, take the sprint branch's file and add
    the notes again with the same command; anything else stays a conflict."""
    hb = _bmad()
    tree = hb.container_rel(ctx.root)      # the lane's own tree can't be read mid-conflict
    todo, resolved, handled = [], [], set()
    for f in conflicted:
        if not hb.is_ticket_file(tree, f):
            continue
        base, ours, theirs = (_stage_blob(wt, n, f) for n in (1, 2, 3))
        if base is None or ours is None or theirs is None:
            continue
        added = hb.added_notes(os.path.basename(f), base.decode("utf-8", "replace"), theirs.decode("utf-8", "replace"))
        if added is None:
            continue
        git(["checkout", "--ours", "--", f], cwd=wt)
        git(["add", "--", f], cwd=wt)
        handled.add(f)
        todo.append((f, added))
    epics = {e["slug"]: n for n, e in hb.board(ctx.root)["epics"].items()} if todo else {}
    for f, added in todo:
        for entry, note in added:
            folder = Path(f).parent.parent.name
            nested = Path(f).parent.parent.parent.name == "tickets"
            ref = os.path.basename(f) if entry is None else (f"{epics.get(folder)}.{entry}" if nested else entry)
            try:
                hb.tickets_write(wt, "note", ref, note)
            except hb.BmadError as e:
                # its build started in the meantime and has already read the ticket
                msg = f"没能把备注补回 ticket {ref}（{str(e)[:160]}）：{note}"
                print(f"WARN={msg}")
                if lane is not None:
                    lane.setdefault("notes", []).append(msg)
        git(["add", "--", f], cwd=wt)
        resolved.append(f"{f} (取 sprint 分支版本，补回 {len(added)} 条备注)")
    return resolved, handled


def _check_ticket_tree(ctx, lane, wt: Path):
    """BMad 7.x: the merged ticket tree still loads."""
    if not _bmad().is_v7(ctx.root):
        return
    try:
        _bmad().board(wt)
    except _bmad().BmadError as e:
        _hold(ctx, lane, "ledger", f"合流 rebase 后 ticket 树读不出来：{e}；sprint 分支未改动", f"WORKTREE={wt}")


def _auto_resolve(ctx, wt: Path, artifacts_rel: str, lane=None):
    """Resolve conflicts in the shared ledgers. During a rebase, stage 2 ('ours') is
    the sprint branch being rebased onto, stage 3 ('theirs') the story's commit.
      sprint-status.yaml / epic-N-context.md → sprint 分支版本（build-sync 会把本 story 的状态写回）
      deferred-work.md                        → 按 FU 三方合并（追加型账本，issue #30）
      ticket 树（BMad 7.x）                   → sprint 分支版本，再把本路加的备注重放上去（issue #64）
    Returns (resolved, remaining)."""
    resolved, remaining = [], []
    prefix = artifacts_rel.rstrip("/") + "/"
    conflicted = _conflicted(wt)
    handled = set()
    if ctx is not None and lane is not None and (ctx.config.get("submodules") or {}):
        sub_resolved, handled = _resolve_submodules(ctx, lane, wt, conflicted)
        resolved += sub_resolved
    if ctx is not None and _bmad().is_v7(ctx.root):
        tk_resolved, tk_handled = _resolve_ticket_files(ctx, lane, wt, conflicted)
        resolved += tk_resolved
        handled = set(handled) | tk_handled
    for f in conflicted:
        if f in handled:
            continue
        inside = f.startswith(prefix) and "/" not in f[len(prefix):]
        name = os.path.basename(f)
        if inside and LEDGER_TAKE_OURS_RE.match(name):
            if _stage_blob(wt, 2, f) is not None:
                git(["checkout", "--ours", "--", f], cwd=wt)
                git(["add", "--", f], cwd=wt)
            else:
                git(["rm", "-q", "-f", "--", f], cwd=wt)
            resolved.append(f"{f} (取 sprint 分支版本)")
        elif inside and name in LEDGER_UNION:
            merged, how = _merge_ledger(_stage_blob(wt, 1, f) or b"", _stage_blob(wt, 2, f) or b"",
                                        _stage_blob(wt, 3, f) or b"")
            write_atomic(wt / f, merged)
            git(["add", "--", f], cwd=wt)
            resolved.append(f"{f} (按 FU 合并)" if how == "per-FU" else f"{f} (union 合并，账本里有重复的 FU id)")
        else:
            remaining.append(f)
    return resolved, remaining


def _git_env():
    env = dict(os.environ, GIT_EDITOR="true", GIT_SEQUENCE_EDITOR="true")
    return env


def _drive_rebase(ctx, wt: Path, lane) -> list:
    """Advance an in-progress rebase as far as ledger auto-resolution allows.
    Returns the remaining (code) conflict files; [] means the rebase finished."""
    artifacts_rel = ctx.artifacts_rel()
    for _ in range(500):
        if not _rebase_in_progress(wt):
            return []
        resolved, remaining = _auto_resolve(ctx, wt, artifacts_rel, lane)
        if resolved:
            lane.setdefault("notes", []).extend(f"auto-resolved: {r}" for r in resolved)
        if remaining:
            return remaining
        r = git(["-c", "core.hooksPath=/dev/null", "rebase", "--continue"], cwd=wt, env=_git_env())
        if r.returncode != 0 and not _conflicted(wt) and _rebase_in_progress(wt):
            # nothing left to commit for this pick (the ledger resolution emptied it)
            if git(["diff", "--cached", "--quiet"], cwd=wt).returncode == 0:
                git(["-c", "core.hooksPath=/dev/null", "rebase", "--skip"], cwd=wt, env=_git_env())
            else:
                _hold(ctx, lane, "rebase", f"rebase --continue 失败：{r.stderr.strip()[:300]}",
                      f"WORKTREE={wt}", f"STDERR={r.stderr.strip()[:500]}")
    _hold(ctx, lane, "rebase", "rebase 推进次数超限（500 步仍未结束）", f"WORKTREE={wt}")
    return []


def _is_ancestor(ctx, a, b) -> bool:
    return git(["merge-base", "--is-ancestor", a, b], cwd=ctx.root).returncode == 0


# issue #33: a lane whose conflict was resolved can conflict again on the re-run
# when another lane was merged in between and touched the same files. That is a
# new conflict, not the same one coming back: the dispatcher may send the
# merge-fix agent once more. The sprint head each conflict was found on is kept
# on the lane; MERGE_FIX tells the dispatcher what to do.
MAX_CONFLICT_ATTEMPTS = 3


def _conflict_with(ctx, lane, since: str, onto: str, files: list) -> tuple[list, list]:
    """Merged lanes / commits in since..onto that touched any of `files`.
    Returns ([lane keys], ["<short sha> <subject>"])."""
    if not since or not onto or not files:
        return [], []
    r = git(["log", "--format=%H %s", f"{since}..{onto}", "--", *files], cwd=ctx.root)
    commits = [ln for ln in r.stdout.splitlines() if ln.strip()]
    if not commits:
        return [], []
    shas = {ln.split(" ", 1)[0] for ln in commits}
    keys = []
    for k, other in sorted(ctx.all_lanes().items()):
        mh = other.get("merged_head")
        if k == lane["key"] or not mh or not other.get("onto"):
            continue
        r = git(["rev-list", f"{other['onto']}..{mh}"], cwd=ctx.root)
        if shas & set(r.stdout.split()):
            keys.append(k)
    return keys, [f"{ln[:12]}{ln[40:]}" for ln in commits[:8]]


def _emit_conflict(ctx, lane, wt, remaining) -> int:
    onto = lane.get("onto") or ""
    hist = lane.setdefault("conflicts", [])
    prev = hist[-1] if hist else None
    same_rebase = bool(prev and prev.get("onto") == onto)
    if same_rebase:
        # the rebase found on this sprint head is still going (nobody finished it,
        # or it stopped at a later commit): same attempt
        prev["files"] = sorted(set(prev.get("files") or []) | set(remaining))
        attempt = len(hist)
    else:
        hist.append({"onto": onto, "files": list(remaining), "at": now_iso()})
        attempt = len(hist)
    since = (prev or {}).get("onto") if prev and not same_rebase else (lane.get("base") or "")
    with_keys, with_commits = _conflict_with(ctx, lane, since, onto, remaining)
    hist[-1]["with"] = with_keys
    stopped = git(["rev-parse", "--verify", "--quiet", "REBASE_HEAD"], cwd=wt).stdout.strip()
    k = _commit_keys(ctx, f"{stopped}~1..{stopped}") if stopped else []
    if k and not hist[-1].get("commit_key"):
        hist[-1]["commit"], hist[-1]["commit_key"] = stopped, list(k[0][1])
    if same_rebase:
        fix, why = "person", "sprint 分支没动，还是上一次没解完的冲突（这次 rebase 已经交给过合流冲突子 agent）"
    elif attempt == 1:
        fix, why = "allowed", "第一次冲突"
    elif not with_commits:
        fix, why = "person", "上次冲突之后 sprint 分支前进了，但新合入的提交没有改过这次的冲突文件"
    elif attempt > MAX_CONFLICT_ATTEMPTS:
        fix, why = "person", f"这一路已经冲突 {attempt} 次（上限 {MAX_CONFLICT_ATTEMPTS}）"
    else:
        fix, why = "allowed", "上次冲突解完之后 sprint 分支又合入了改过这些文件的提交，是新的冲突"
    hist[-1]["merge_fix"] = fix
    lane["phase"] = "conflict"
    lane["conflict_files"] = remaining
    ctx.save_lane(lane)
    print("STATUS=conflict")
    print(f"WORKTREE={wt}")
    for f in remaining:
        print(f"CONFLICT_FILE={f}")
    print(f"CONFLICT_ATTEMPT={attempt}")
    for k in with_keys:
        print(f"CONFLICT_WITH={k}")
    for c in with_commits:
        print(f"CONFLICT_COMMIT={c}")
    print(f"MERGE_FIX={fix}")
    print(f"MERGE_FIX_REASON={why}")
    return 3


# issue #25: integrate rebases a lane whose base fell behind the sprint branch,
# and every lane commit gets a new hash. The spec (follow-up / codex handling
# notes) and the codex report frontmatter (`head:`) still cite the lane-side
# hashes, which end up on no branch. The commits are matched by author, author
# date and subject (a rebase keeps all three; patch-id does not survive a replay
# onto a moved base), the pairs are kept on the lane, appended to the spec as a
# table and added to the codex report as `head_rebased:`. The original text is
# not rewritten.

def _commit_keys(ctx, rng: str) -> list:
    r = git(["log", "--reverse", "--format=%H%x1f%an%x1f%ae%x1f%at%x1f%s", rng], cwd=ctx.root)
    out = []
    for ln in r.stdout.splitlines():
        parts = ln.split("\x1f")
        if len(parts) == 5:
            out.append((parts[0], tuple(parts[1:]), parts[4]))
    return out


def _rewritten(lane, sha: str):
    sha = (sha or "").strip().lower()
    if len(sha) < 7:
        return None
    for p in lane.get("rewrites") or []:
        if p["old"].startswith(sha) or sha.startswith(p["old"]):
            return p["new"]
    return None


def _rebased_baseline(ctx, lane, rev: str) -> str | None:
    """Where a baseline recorded before the rebase is now: the rewritten commit when
    it was one of the lane's own, `onto` when it was the sprint commit the lane was
    cut from (bmad-build-auto's usual baseline_revision). None: unchanged."""
    moved = _rewritten(lane, rev)
    if moved:
        return moved
    onto = lane.get("onto") or ""
    if not lane.get("rebased") or not onto:
        return None
    full = git(["rev-parse", "--verify", "--quiet", f"{rev}^{{commit}}"], cwd=ctx.root).stdout.strip()
    return onto if full and full != onto and _is_ancestor(ctx, full, onto) else None


def _record_rewrites(ctx, lane, wt: Path):
    key, branch = lane["key"], lane["branch"]
    old = _commit_keys(ctx, f"{lane['base']}..{lane['orig_head']}")
    new = {k: sha for sha, k, _ in _commit_keys(ctx, f"{lane['onto']}..{branch}")}
    pairs = [{"old": sha, "new": new[k], "subject": subj} for sha, k, subj in old if k in new and new[k] != sha]
    lane["rewrites"] = pairs
    ctx.save_lane(lane)
    if not pairs:
        return
    onto12 = lane["onto"][:12]
    title = f"合流 rebase 后的提交对应（sprint 分支 {onto12}）"
    rel = _lane_spec(ctx, key, wt)
    touched = []
    if rel and (wt / rel).is_file():
        try:
            old_bl = str(_harness_spec_mod().parse_frontmatter(str(wt / rel)).get("baseline_revision") or "").strip()
        except (ImportError, AttributeError):
            old_bl = ""
        new_bl = _rebased_baseline(ctx, lane, old_bl) if old_bl else None
        if new_bl:   # issue #48: a later codex-catchup / follow-up reads it as the review base
            full = git(["rev-parse", "--verify", "--quiet", f"{old_bl}^{{commit}}"], cwd=ctx.root).stdout.strip()
            res = _move_baseline(wt / rel, full or old_bl, new_bl)
            if "→" in res:
                print(f"SPEC_BASELINE_MOVED={res}")
                touched.append(rel)
    if rel and (wt / rel).is_file():
        text = (wt / rel).read_text(encoding="utf-8")
        # a table for an earlier onto (sprint branch moved, rebased again) is stale
        text_wo = re.sub(r"(?ms)^### 合流 rebase 后的提交对应（(?!sprint 分支 " + re.escape(onto12) + r"）).*?(?=^#{1,3} |\Z)",
                         "", text).rstrip("\n") + "\n"
        if title not in text:
            text = text_wo
            rows = [f"### {title}", "",
                    f"合流时这一路被 rebase 到 sprint 分支的 {onto12} 上，下面这些提交换了 hash。"
                    "本文和 codex 报告里引用的旧 hash 按这张表找 sprint 分支上的提交（原文不改）。", ""]
            # issue #45: commits whose changes the rebase altered (conflicts resolved inside
            # them); issue #52: which files, and the ones where only the ledger or the context moved
            changed = {c["old"] for c in lane.get("rewritten_changed") or []}
            marks = _rewrite_marks(lane)
            if changed:
                rows[-1:-1] = [f"其中 {len(changed)} 个提交在 rebase 时内容变了（冲突在 rebase 停下的地方解决，改动并进了"
                               "这些提交，单独的修补提交里看不到），最后一列标着「变了」。对比旧提交："
                               "`git range-diff <旧>~1..<旧> <新>~1..<新>`。"]
            if marks:
                rows += ["| lane 内的旧 hash | sprint 分支上的新 hash | 提交说明 | rebase 时内容 |", "|---|---|---|---|"]
            else:
                rows += ["| lane 内的旧 hash | sprint 分支上的新 hash | 提交说明 |", "|---|---|---|"]
            for p in pairs:
                mark = f" {marks.get(p['old'], '')} |" if marks else ""
                rows.append(f"| {p['old'][:12]} | {p['new'][:12]} | {p['subject'].replace('|', '/')[:120]} |{mark}")
            write_atomic(wt / rel, _with_block(text, "\n".join(rows), inside_contract=False))
            if rel not in touched:
                touched.append(rel)
    rep = f"{ctx.artifacts_rel().rstrip('/')}/{key}.codex-review.md"
    if (wt / rep).is_file():
        text = (wt / rep).read_text(encoding="utf-8")
        fm = re.match(r"^---\r?\n(.*?\r?\n)---\r?\n", text, re.S)
        hm = re.search(r"(?m)^head:[ \t]*['\"]?([0-9a-fA-F]{7,40})['\"]?[ \t]*(\r?)$", fm.group(1)) if fm else None
        moved = _rewritten(lane, hm.group(1)) if hm else None
        if moved and not re.search(r"(?m)^head_rebased:", fm.group(1)):
            at = fm.start(1) + hm.end()
            text = text[:at] + f"\nhead_rebased: {moved}" + (hm.group(2) or "") + text[at:]
            write_atomic(wt / rep, text)
            touched.append(rep)
    for p in pairs:
        print(f"REWRITTEN={p['old'][:12]} → {p['new'][:12]} {p['subject'][:80]}")
    if touched:
        r = git(["add", "--", *touched], cwd=wt)
        if r.returncode == 0:
            r = git(["commit", "-q", "-m", f"docs({key}): record commit hashes rewritten by the integrate rebase"], cwd=wt)
        if r.returncode != 0:
            # a record of the rewrite is not worth holding the merge for
            git(["reset", "-q", "--", *touched], cwd=wt)
            git(["checkout", "-q", "--", *touched], cwd=wt)
            print(f"WARN=没能把提交对应表写进 {', '.join(touched)}（{(r.stderr or r.stdout).strip()[-200:]}），"
                  "对应关系只记在 lane 状态的 rewrites 里")
            return
        head = git(["rev-parse", "HEAD"], cwd=wt).stdout.strip()
        if head:
            lane.setdefault("notes", []).append(f"rewrites recorded in {', '.join(touched)} ({head[:12]})")
            ctx.save_lane(lane)
            print(f"REWRITE_RECORDED={head[:12]} {' '.join(touched)}")


# issue #35: several lanes take the next free number of a shared sequence (database
# migrations `NNNNNN_*.sql`) from the sprint branch they started on, and pick the
# same one. Before the rebase, integrate compares the numbers this lane added with
# the ones the sprint branch gained since the lane's base: when they collide or
# would apply out of order, the lane's files are renamed to follow the sprint
# branch's highest number (in merge order), references to the old file stems in
# the files this lane changed are rewritten, `sequence_renumber_command` runs for
# whatever else refers to the numbers, and the result is committed on the lane.

def _seq_submodule(ctx, glob_pat: str) -> str:
    """issue #41: the configured submodule a sequence glob lies in, else ''."""
    for p in sorted(ctx.config.get("submodules") or {}, key=len, reverse=True):
        if glob_pat.startswith(p + "/"):
            return p
    return ""


def _sub_repo_with(ctx, wt, path: str, sha: str):
    """The main worktree's or the lane's checkout of submodule `path` that has `sha`."""
    for repo in [ctx.root / path] + ([Path(wt) / path] if wt else []):
        if _is_repo_root(repo) and _has_commit(repo, sha):
            return repo
    return None


def _sequence_files(ctx, rev: str, glob_pat: str, rx, wt=None) -> dict:
    """{path: (number, number text, match span in basename)} of files at `rev`.
    A glob inside a configured submodule is matched against the submodule commit
    the gitlink points at in `rev` (paths stay relative to the parent repository)."""
    sub = _seq_submodule(ctx, glob_pat)
    if sub:
        tree = _gitlink_at(ctx.root, rev, sub)
        repo = _sub_repo_with(ctx, wt, sub, tree) if tree else None
        if repo is None:
            return {}
        inner = glob_pat[len(sub) + 1:]
        m = re.search(r"[*?\[]", inner)
        lit = inner[:m.start()] if m else inner
        spec = ["--", lit.rsplit("/", 1)[0]] if "/" in lit else []
        r = git(["ls-tree", "-r", "--name-only", "-z", tree, *spec], cwd=repo)
        names = [f"{sub}/{p}" for p in r.stdout.split("\0") if p]
    else:
        names = git(["ls-tree", "-r", "--name-only", "-z", rev], cwd=ctx.root).stdout.split("\0")
    out = {}
    for path in names:
        if not path or not fnmatch.fnmatchcase(path, glob_pat):
            continue
        m = rx.search(os.path.basename(path))
        if m and m.group(1).isdigit():
            out[path] = (int(m.group(1)), m.group(1), m.span(1))
    return out


def sequence_tops(ctx, rev: str) -> dict:
    """{name: highest number at rev} for the configured sequences."""
    out = {}
    for name, glob_pat in (ctx.config.get("sequences") or {}).items():
        rx = re.compile(ctx.config.get("sequence_patterns", {}).get(name) or r"^(\d+)")
        nums = [n for n, _t, _s in _sequence_files(ctx, rev, glob_pat, rx).values()]
        out[name] = max(nums) if nums else None
    return out


def _renumber_sequences(ctx, lane, wt: Path, sprint_head: str, lane_head: str) -> str:
    seqs = ctx.config.get("sequences") or {}
    if not seqs:
        return lane_head
    key = lane["key"]
    base = git(["merge-base", sprint_head, lane_head], cwd=ctx.root).stdout.strip()
    if not base:
        return lane_head
    added_all = set(git(["diff", "--name-only", "-z", "--diff-filter=A", base, lane_head],
                        cwd=ctx.root).stdout.split("\0"))
    changed = [p for p in git(["diff", "--name-only", "-z", "--diff-filter=AM", base, lane_head],
                              cwd=ctx.root).stdout.split("\0") if p]
    # issue #41: a sequence inside a configured submodule. What the lane added
    # there is the diff between the gitlinks at the base and at the lane head.
    sub_of = {name: _seq_submodule(ctx, g) for name, g in seqs.items()}
    sub_lane = {}
    for sub in sorted({s for s in sub_of.values() if s}):
        sl, sb = _gitlink_at(ctx.root, lane_head, sub), _gitlink_at(ctx.root, base, sub)
        repo = _sub_repo_with(ctx, wt, sub, sl) if sl and sb and sl != sb else None
        if repo is None or not _has_commit(repo, sb):
            continue
        sub_lane[sub] = sl
        for flt, acc in (("A", None), ("AM", changed)):
            ps = [f"{sub}/{p}" for p in git(["diff", "--name-only", "-z", f"--diff-filter={flt}", sb, sl],
                                            cwd=repo).stdout.split("\0") if p]
            if acc is None:
                added_all |= set(ps)
            else:
                acc += ps
    plans = []
    for name, glob_pat in seqs.items():
        try:
            rx = re.compile(ctx.config.get("sequence_patterns", {}).get(name) or r"^(\d+)")
        except re.error as e:
            print(f"WARN=sequence_patterns.{name} 不是合法的正则（{e}），跳过这个编号")
            continue
        mine = {p: v for p, v in _sequence_files(ctx, lane_head, glob_pat, rx, wt).items() if p in added_all}
        if not mine:
            continue
        sprint = _sequence_files(ctx, sprint_head, glob_pat, rx, wt)
        at_base = {v[0] for v in _sequence_files(ctx, base, glob_pat, rx, wt).values()}
        others = {v[0] for v in sprint.values()} - at_base
        lane_nums = sorted({v[0] for v in mine.values()})
        if not others or lane_nums[0] > max(others):
            continue  # nobody else took a number since the lane's base, or the lane already follows them
        top = max(v[0] for v in sprint.values())
        new_num = {n: top + 1 + i for i, n in enumerate(lane_nums)}
        moves = []
        for path, (n, text, (a, b)) in sorted(mine.items()):
            bn = os.path.basename(path)
            nb = bn[:a] + str(new_num[n]).zfill(len(text)) + bn[b:]
            moves.append((path, str(Path(path).parent / nb) if "/" in path else nb, text, str(new_num[n]).zfill(len(text))))
        plans.append((name, moves))
    if not plans:
        return lane_head
    # the renames inside a submodule are made in the lane's checkout of it, on the
    # lane's own submodule branch, and committed there before the parent commit
    subs_touched = sorted({sub_of[name] for name, _m in plans if sub_of[name]})

    def undo(clean=False):
        git(["reset", "-q", "--hard", lane_head], cwd=wt)
        if clean:
            git(["clean", "-qfd"], cwd=wt)
        for s in subs_touched:
            git(["reset", "-q", "--hard", sub_lane[s]], cwd=wt / s)
            if clean:
                git(["clean", "-qfd"], cwd=wt / s)

    for s in subs_touched:
        if not _is_repo_root(wt / s) or git(["rev-parse", "HEAD"], cwd=wt / s).stdout.strip() != sub_lane[s] \
                or git(["status", "--porcelain", "--untracked-files=no"], cwd=wt / s).stdout.strip():
            _hold(ctx, lane, "sequence", f"要在子模块 {s} 里顺延编号，但 lane 里的子模块没有检出在本路的提交 "
                  f"{sub_lane[s][:12]}，或者有没提交的改动；sprint 分支未改动", f"WORKTREE={wt}")
    stems = []
    for name, moves in plans:
        sub = sub_of[name]
        for old, new, _ot, _nt in moves:
            if (wt / new).exists():
                undo()
                _hold(ctx, lane, "sequence", f"顺延编号时目标文件 {new} 已经存在；sprint 分支未改动", f"WORKTREE={wt}")
            if sub:
                r = git(["mv", "--", old[len(sub) + 1:], new[len(sub) + 1:]], cwd=wt / sub)
            else:
                r = git(["mv", "--", old, new], cwd=wt)
            if r.returncode != 0:
                undo()
                _hold(ctx, lane, "sequence", f"git mv {old} {new} 失败：{r.stderr.strip()[:200]}；sprint 分支未改动",
                      f"WORKTREE={wt}")
            stems.append((os.path.basename(old).split(".")[0], os.path.basename(new).split(".")[0]))
            print(f"RENUMBERED={name} {old} → {new}")
    # references to the old file names in what this lane wrote (a boundary list, a test)
    moved = {old: new for _n, ms in plans for old, new, _a, _b in ms}
    touched = []
    for rel in changed:
        rel = moved.get(rel, rel)
        f = wt / rel
        try:
            text = f.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        new_text = text
        for so, sn in stems:
            if so and so != sn:
                new_text = re.sub(r"(?<![0-9A-Za-z_])" + re.escape(so) + r"(?![0-9A-Za-z])", sn, new_text)
        if new_text != text:
            write_atomic(f, new_text)
            touched.append(rel)
    for rel in touched:
        print(f"RENUMBER_REF={rel}")
    hook = str(ctx.config.get("sequence_renumber_command") or "").strip()
    if hook:
        for name, moves in plans:
            env = dict(os.environ, SUPERH_KEY=key, SUPERH_WORKTREE=str(wt), SUPERH_MAIN_ROOT=str(ctx.root),
                       SUPERH_SEQUENCE=name,
                       SUPERH_RENUMBER="\n".join(dict.fromkeys(f"{ot} {nt}" for _o, _n, ot, nt in moves)),
                       SUPERH_RENUMBER_FILES="\n".join(f"{o} {n}" for o, n, _a, _b in moves))
            r = run_group(["sh", "-c", hook], cwd=wt, env=env, timeout=int(ctx.config.get("hook_timeout_sec") or 1800),
                          on_start=_record_child(ctx, lane))
            if r["timed_out"] or r["rc"] != 0:
                out = (r["out"] + r["err"]).strip()[-2000:]
                undo(clean=True)
                _hold(ctx, lane, "sequence",
                      f"顺延 {name} 编号后 sequence_renumber_command 没有成功"
                      f"（{'超时' if r['timed_out'] else 'exit=' + str(r['rc'])}），lane 已退回顺延之前；sprint 分支未改动",
                      f"WORKTREE={wt}", "RENUMBER_OUTPUT<<", out, ">>")
        print("SEQUENCE_HOOK=ok")
    desc = "; ".join(f"{name} " + ", ".join(dict.fromkeys(f"{a}→{b}" for _o, _n, a, b in moves)) for name, moves in plans)
    sub_commits = {}
    for s in subs_touched:
        git(["add", "-A"], cwd=wt / s)
        r = git(["commit", "-q", "-m", f"chore({key}): renumber {desc} after lanes merged first"], cwd=wt / s)
        if r.returncode != 0:
            undo()
            _hold(ctx, lane, "sequence", f"在子模块 {s} 里提交顺延的编号失败：{(r.stderr or r.stdout).strip()[:300]}；"
                  "sprint 分支未改动", f"WORKTREE={wt}")
        sub_commits[s] = git(["rev-parse", "HEAD"], cwd=wt / s).stdout.strip()
        print(f"RENUMBER_SUBMODULE_COMMIT={s} {sub_commits[s][:12]}")
    git(["add", "-A"], cwd=wt)
    r = git(["commit", "-q", "-m", f"chore({key}): renumber {desc} after lanes merged first"], cwd=wt)
    if r.returncode != 0:
        undo()
        _hold(ctx, lane, "sequence", f"提交顺延的编号失败：{(r.stderr or r.stdout).strip()[:300]}；sprint 分支未改动",
              f"WORKTREE={wt}")
    head = git(["rev-parse", "HEAD"], cwd=wt).stdout.strip()
    lane.setdefault("notes", []).append(f"renumbered {desc} ({head[:12]})")
    lane.setdefault("renumbered", []).append({"onto": sprint_head, "what": desc, "commit": head, "at": now_iso(),
                                              **({"submodule_commits": sub_commits} if sub_commits else {})})
    ctx.save_lane(lane)
    print(f"RENUMBER_COMMIT={head[:12]}")
    return head


# issue #45 (1): a lane that was not rebased keeps the tree B1 verified, but B1's
# verification does not always finish (a full disk, a shared build directory moved
# away mid-compile); the worker still reports ready and only the spec says which
# tests did not run. The worker now says so (`report --verify incomplete --note`):
# such a lane runs verify_command at merge whether rebased or not, and without a
# verify_command the gap is printed and stays on the board until the epic retro.
# `verify_when: always` runs verify_command for every lane.

def _worker_verify(ctx, lane) -> dict:
    """What the worker reported about B1's verification ({} = nothing to add)."""
    res = read_json(ctx.lane_path(lane["key"], "result")) or {}
    if res.get("verify") == "incomplete":
        return {"status": "incomplete", "note": str(res.get("verify_note") or "")}
    return {}


def _verify_reason(ctx, lane) -> str:
    """Why verify_command runs for this lane ("" = it doesn't)."""
    if lane.get("repair"):
        return "repair"
    if (lane.get("worker_verify") or {}).get("status") == "incomplete":
        return "worker-incomplete"
    if lane.get("rebased"):
        return "rebased"
    if lane.get("hook_changed"):
        return "hook-changed"
    if ctx.config.get("verify_when") == "always":
        return "always"
    return ""


# issue #45 (2): conflicts are resolved where the rebase stopped, so the resolution
# becomes part of the rewritten story commit; the separate `fix(<KEY>): resolve
# merge` commit only holds what came after the rebase. Nothing showed which commits
# the rebase changed. After the rebase the commit pairs (#25) are compared by their
# changed lines (diff -U0, line numbers and blob ids left out, so a commit replayed
# cleanly onto a moved base compares equal); the ledgers integrate resolves itself
# and the submodule pointers it merges are left out of the comparison. Commits
# whose changes differ are kept on the lane (`rewritten_changed`), marked in the
# spec's hash table and optionally checked one by one (rebase_commit_check_command
# in a detached temporary worktree; a failure holds the lane).

def _ledger_excludes(ctx) -> list:
    prefix = ctx.artifacts_rel().rstrip("/") + "/"
    out = [f":(exclude,glob){prefix}sprint-status.yaml", f":(exclude,glob){prefix}epic-*-context.md"]
    if _bmad().is_v7(ctx.root):
        out.append(f":(exclude,glob){prefix}{_bmad().LEDGER_NAME}")
        out.append(f":(exclude,glob){_bmad().container_rel(ctx.root) or prefix}**/tickets.toml")
    out += [f":(exclude,glob){prefix}{n}" for n in LEDGER_UNION]
    out += [f":(exclude,glob){p}" for p in (ctx.config.get("submodules") or {})]
    return out


def _change_prints(ctx, sha: str, context: int, pathspec=()) -> dict:
    """path → fingerprint of what commit `sha` does to it (line numbers and blob ids
    left out), with `context` lines around each hunk."""
    r = git(["diff-tree", "--root", "--no-commit-id", "-r", "-p", f"-U{context}", "--no-color", "--no-ext-diff",
             "--no-renames", sha, "--", ".", *pathspec], cwd=ctx.root, raw=True)
    out, h, in_hunk = {}, None, False
    for ln in r.stdout.split(b"\n"):
        if ln.startswith(b"diff --git "):
            # --no-renames: `a/<path> b/<path>`, the same path twice
            half = ln[len(b"diff --git "):]
            half = half[:(len(half) - 1) // 2].strip(b'"')
            h, in_hunk = hashlib.sha1(), False
            out[half[2:].decode("utf-8", "replace")] = h
            continue
        if h is None or (not in_hunk and ln.startswith(b"index ")):
            continue
        if ln.startswith(b"@@"):
            ln, in_hunk = b"@@", True
        h.update(ln + b"\n")
    return {k: v.hexdigest() for k, v in out.items()}


def _rewrite_marks(lane) -> dict:
    """old hash → what the rebase did to that commit, for the spec table (issue #52)."""
    out: dict = {}

    def files(c):
        fs = c.get("files") or []
        return ("：" + "、".join(fs[:4]) + (f" 等 {len(fs)} 个文件" if len(fs) > 4 else "")).replace("|", "/") if fs else ""
    for field, word in (("rewritten_changed", "变了"), ("rewritten_ledger", "账本自动合并"), ("rewritten_context", "上下文变了")):
        for c in lane.get(field) or []:
            out.setdefault(c["old"], []).append(word + files(c))
    for old in lane.get("rewritten_conflict") or []:
        out.setdefault(old, []).append("解过冲突")
    return {k: "；".join(v) for k, v in out.items()}


def _conflict_commits(lane, old: list) -> list:
    """Old hashes of the lane commits a rebase stopped on. A second rebase stops on
    rewritten copies, so they are matched by author, date and subject."""
    keys = [tuple(c["commit_key"]) for c in lane.get("conflicts") or [] if c.get("commit_key")]
    return [sha for sha, k, _ in old if tuple(k) in keys]


def _rebase_changes(ctx, lane, wt: Path):
    """Record the rewritten commits whose changes differ from the lane's originals;
    run rebase_commit_check_command on each of them."""
    if not (lane.get("rebased") and lane.get("orig_head") and lane.get("onto")):
        return
    key = lane["key"]
    old = _commit_keys(ctx, f"{lane['base']}..{lane['orig_head']}")
    new = {k: sha for sha, k, _ in _commit_keys(ctx, f"{lane['onto']}..{lane['branch']}")}
    excl = _ledger_excludes(ctx)
    changed, ledger, context = [], [], []
    for sha, k, subj in old:
        if k not in new or new[k] == sha:
            continue
        rec = {"old": sha, "new": new[k], "subject": subj}
        a, b = _change_prints(ctx, sha, 0), _change_prints(ctx, new[k], 0)
        own = set(_change_prints(ctx, sha, 0, excl)) | set(_change_prints(ctx, new[k], 0, excl))
        diff = sorted(f for f in set(a) | set(b) if a.get(f) != b.get(f))
        code = [f for f in diff if f in own]
        if code:
            changed.append(dict(rec, files=code[:20]))
        if len(code) < len(diff):
            ledger.append(dict(rec, files=[f for f in diff if f not in own][:20]))
        # the changed lines are the same, the lines around them are not: somebody
        # else's edit now stands next to this commit's (issue #52)
        a, b = _change_prints(ctx, sha, 3, excl), _change_prints(ctx, new[k], 3, excl)
        near = sorted(f for f in set(a) & set(b) if a[f] != b[f] and f not in code)
        if near:
            context.append(dict(rec, files=near[:20]))
    lane["rewritten_changed"], lane["rewritten_ledger"], lane["rewritten_context"] = changed, ledger, context
    lane["rewritten_conflict"] = _conflict_commits(lane, old)
    ctx.save_lane(lane)
    print(f"REBASE_CHANGED={len(changed)}")
    for c in changed:
        print(f"REBASE_CHANGED_COMMIT={c['old'][:12]} → {c['new'][:12]} {c['subject'][:80]}")
    for c in context:
        print(f"REBASE_CONTEXT_COMMIT={c['old'][:12]} → {c['new'][:12]} {'、'.join(c['files'][:6])}")
    cmd = str(ctx.config.get("rebase_commit_check_command") or "").strip()
    if not cmd or not changed:
        return
    checked = lane.setdefault("rebase_checked", {})
    tmp = ctx.wt_root / f".rebase-check-{key}"
    for c in changed:
        if checked.get(c["new"]) in ("passed", "accepted"):
            continue
        if checked.get(c["new"]) == "failed" and getattr(ctx, "accept_rebase_check", False):
            checked[c["new"]] = "accepted"
            lane.setdefault("notes", []).append(f"rebase check failure accepted for {c['new'][:12]}")
            ctx.save_lane(lane)
            print(f"REBASE_CHECK={c['new'][:12]} accepted")
            continue
        _drop_check_worktree(ctx, tmp)
        tmp.parent.mkdir(parents=True, exist_ok=True)
        r = git(["worktree", "add", "-q", "--detach", str(tmp), c["new"]], cwd=ctx.root)
        if r.returncode != 0:
            _hold(ctx, lane, "rebase_check", f"没能为 {c['new'][:12]} 建临时 worktree：{(r.stderr or r.stdout).strip()[:300]}；"
                  "sprint 分支未改动", f"WORKTREE={wt}")
        files = git(["diff-tree", "--no-commit-id", "-r", "--name-only", c["new"]], cwd=ctx.root).stdout.strip()
        env = dict(os.environ, SUPERH_KEY=key, SUPERH_WORKTREE=str(wt), SUPERH_MAIN_ROOT=str(ctx.root),
                   SUPERH_CHECK_WORKTREE=str(tmp), SUPERH_COMMIT=c["new"], SUPERH_OLD_COMMIT=c["old"],
                   SUPERH_COMMIT_FILES=files)
        try:
            pr = run_group(["sh", "-c", cmd], cwd=tmp, env=env, timeout=int(ctx.config.get("hook_timeout_sec") or 1800),
                           on_start=_record_child(ctx, lane))
        finally:
            _drop_check_worktree(ctx, tmp)
        if pr["timed_out"] or pr["rc"] != 0:
            checked[c["new"]] = "failed"
            ctx.save_lane(lane)
            _hold(ctx, lane, "rebase_check",
                  f"rebase 时内容变了的提交 {c['new'][:12]}（{c['subject'][:80]}，原提交 {c['old'][:12]}）没通过 "
                  f"rebase_commit_check_command（{'超时' if pr['timed_out'] else 'exit=' + str(pr['rc'])}）；sprint 分支未改动",
                  f"WORKTREE={wt}", f"REBASE_CHECK_COMMIT={c['new']}", f"REBASE_CHECK_OLD={c['old']}",
                  "REBASE_CHECK_OUTPUT<<", (pr["out"] + pr["err"]).strip()[-3000:], ">>")
        checked[c["new"]] = "passed"
        ctx.save_lane(lane)
        print(f"REBASE_CHECK={c['new'][:12]} ok")


def _drop_check_worktree(ctx, tmp: Path):
    if tmp.exists():
        git(["worktree", "remove", "--force", str(tmp)], cwd=ctx.root)
        shutil.rmtree(tmp, ignore_errors=True)
    git(["worktree", "prune"], cwd=ctx.root)


# issue #45 (5): numbers kept inside documents (IM-nnn, Qnnn) collide like file
# numbers do, but `sequences` only sees file names. integrate_hook_command runs on
# every merge, in the lane worktree, after the rebase (or without one) and before
# build-verify / verify_command; what it changes becomes one commit on the lane.

def _integrate_hook(ctx, lane, wt: Path, sprint_head: str) -> str:
    cmd = str(ctx.config.get("integrate_hook_command") or "").strip()
    if not cmd:
        return ""
    key = lane["key"]
    before = git(["rev-parse", "HEAD"], cwd=wt).stdout.strip()
    env = dict(os.environ, SUPERH_KEY=key, SUPERH_WORKTREE=str(wt), SUPERH_MAIN_ROOT=str(ctx.root),
               SUPERH_BRANCH=lane["branch"], SUPERH_SPRINT_BRANCH=lane["sprint_branch"],
               SUPERH_SPRINT_HEAD=sprint_head, SUPERH_LANE_BASE=str(lane.get("onto") or ""),
               SUPERH_PREPARE_BASE=str(lane.get("base") or ""), SUPERH_REBASED="1" if lane.get("rebased") else "0")
    r = run_group(["sh", "-c", cmd], cwd=wt, env=env, timeout=int(ctx.config.get("hook_timeout_sec") or 1800),
                  on_start=_record_child(ctx, lane))
    out = (r["out"] + r["err"]).strip()[-3000:]

    def fail(why):
        git(["reset", "-q", "--hard", before], cwd=wt)
        git(["clean", "-qfd"], cwd=wt)
        print("INTEGRATE_HOOK=failed")
        _hold(ctx, lane, "hook", f"integrate_hook_command {why}，lane 已退回执行前；sprint 分支未改动",
              f"WORKTREE={wt}", "HOOK_OUTPUT<<", out, ">>")

    if r["timed_out"] or r["rc"] != 0:
        fail(f"没有成功（{'超时' if r['timed_out'] else 'exit=' + str(r['rc'])}）")
    after = git(["rev-parse", "HEAD"], cwd=wt).stdout.strip()
    if after != before and not _is_ancestor(ctx, before, after):
        fail(f"把 lane 的 HEAD 挪到了别处（{before[:12]} → {after[:12]}）")
    if git(["status", "--porcelain", "-uall"], cwd=wt).stdout.strip():
        git(["add", "-A"], cwd=wt)
        c = git(["commit", "-q", "-m", f"chore({key}): integrate hook"], cwd=wt)
        if c.returncode != 0:
            fail(f"的改动没能提交：{(c.stderr or c.stdout).strip()[:300]}")
        after = git(["rev-parse", "HEAD"], cwd=wt).stdout.strip()
    if after == before:
        print("INTEGRATE_HOOK=ok")
        return "ok"
    lane["hook_changed"] = True
    lane.setdefault("notes", []).append(f"integrate hook changed the lane ({before[:12]} → {after[:12]})")
    ctx.save_lane(lane)
    print("INTEGRATE_HOOK=changed")
    print(f"INTEGRATE_HOOK_COMMIT={after[:12]}")
    return "changed"


def _build_verify(ctx, lane, wt: Path):
    bv = run_group(["python3", ".claude/harness/scripts/harness-commit.py", "build-verify", lane["key"]],
                   cwd=wt, on_start=_record_child(ctx, lane))
    return bv["rc"], (bv["out"] + bv["err"]).strip()


def _verify_log(ctx, lane, kind: str, output: str) -> str:
    """The whole output of a failed merge verification; the lane keeps the path."""
    path = ctx.logs / f"{lane['key']}.{kind}-{datetime.datetime.now().strftime('%Y%m%dT%H%M%S')}.log"
    try:
        write_atomic(path, output)
    except OSError:
        return ""
    lane["verify_log"] = str(path)
    return str(path)


def _run_verify(ctx, lane, wt: Path) -> dict:
    """Run parallel.yaml `verify_command` in the lane worktree, whose tree now
    equals the sprint branch after the ff. With verify_when=rebased, a lane that
    was not rebased keeps the tree B1 already verified and is skipped, unless the
    worker said B1's verification did not finish or integrate_hook_command
    changed the lane (issue #45, _verify_reason)."""
    cmd = str(ctx.config.get("verify_command") or "").strip()
    why = _verify_reason(ctx, lane)
    if not cmd:
        return {"status": "skipped-unset", "why": why}
    if not why:
        return {"status": "skipped-not-rebased"}
    print(f"VERIFY_REASON={why}")
    env_state = _ensure_env(ctx, lane)
    if not env_state["ok"]:
        return {"status": "env-failed", "detail": f"合流验证没有运行：{env_state['detail']}", "output": env_state["output"]}
    if env_state["healed"]:
        print(f"SELF_HEAL=env-up {env_state['detail']}")
        lane.setdefault("notes", []).append(f"self-heal before verify: {env_state['detail']}")
    env = dict(os.environ, SUPERH_KEY=lane["key"], SUPERH_WORKTREE=str(wt), SUPERH_MAIN_ROOT=str(ctx.root))
    timeout = int(ctx.config.get("verify_timeout_sec") or 1800)
    retries = int(ctx.config.get("verify_timeout_retries") or 0)
    for n in range(retries + 1):
        try:
            with build_slot(ctx, lane["key"], cmd,
                            on_wait=lambda st: print(f"BUILD_SLOT=waiting（build_slots={st['max']}，在编译："
                                                     f"{'、'.join(str(h.get('key')) for h in st['holders']) or '?'}）")) as slot:
                # a verify_command that calls build-slot itself passes straight through
                venv = dict(env, SUPERH_BUILD_SLOT=str(slot)) if slot is not None else env
                pr = run_group(["sh", "-c", cmd], cwd=wt, env=venv, timeout=timeout, on_start=_record_child(ctx, lane))
        except BuildSlotTimeout as e:
            return {"status": "failed", "detail": f"verify_command 没有运行：{e}", "output": ""}
        out = (pr["out"] + pr["err"])[-4000:]
        if pr["timed_out"] and n < retries:
            # a hung test is usually a one-off; a real failure (exit != 0) is never re-run
            print(f"SELF_HEAL=verify-timeout-retry verify_command 第 {n + 1} 次超时（{timeout}s），重跑一次")
            lane.setdefault("notes", []).append(f"self-heal: verify_command timed out, re-run #{n + 1}")
            continue
        if pr["timed_out"]:
            return {"status": "failed", "output": out, "log": _verify_log(ctx, lane, "verify", pr["out"] + pr["err"]),
                    "detail": f"verify_command 超时（{timeout}s，跑了 {n + 1} 次，它的整个进程组已结束）"}
        if pr["rc"] != 0:
            return {"status": "failed", "detail": f"verify_command exit={pr['rc']}", "output": out,
                    "log": _verify_log(ctx, lane, "verify", pr["out"] + pr["err"])}
        return {"status": "passed"}
    return {"status": "failed", "detail": "verify_command 没有运行", "output": ""}


def _print_merged(ctx, lane, bv_out, recovered=False, verify=""):
    key = lane["key"]
    res = read_json(ctx.lane_path(key, "result")) or {}
    start = git(["rev-parse", "--verify", "--quiet", f"refs/tags/harness/{key}/start^{{commit}}"],
                cwd=ctx.root).stdout.strip()
    print("STATUS=ok")
    if recovered:
        print("RECOVERED=already-merged（上次合流已 ff 进 sprint 分支，但没来得及记录；本次只补记状态，不动 tag）")
    if verify:
        print(f"VERIFY={verify}")
    print(f"MERGED_HEAD={lane['merged_head']}")
    print(f"START={start}")
    m = re.search(r"(?m)^BASELINE_REVISION=(\S+)", bv_out or "")
    if m:
        moved = _rebased_baseline(ctx, lane, m.group(1))
        if moved:
            # B4's codex-skipped marker records the review base: the old one is off-branch,
            # or (issue #48) the commit the lane was cut from, with other lanes on top of it
            print(f"BASELINE_REVISION_REBASED={moved}")
    print(f"CODEX_SKIP_REASON={res.get('codex_skip_reason', '')}")
    print(f"FOLLOWUP_NOTE={res.get('followup_note', '')}")
    for n in lane.get("notes", []):
        if n.startswith("auto-resolved"):
            print(f"NOTE={n}")
    print("BUILD_VERIFY<<")
    print(bv_out)
    print(">>")


def cmd_integrate(ctx, a):
    """Rebase the lane onto the sprint branch, carry the harness tags, re-verify, ff-merge.

    Every step is resumable, and everything a later step depends on is persisted
    before the step that could be interrupted:
      - `onto` (the story's new base) and phase=integrating are saved before any tag
        moves or the ff, so a re-run never has to guess the base from the current
        sprint HEAD (which, after a completed ff, is the story's own last commit);
      - `harness/<KEY>/start` only moves when a rebase actually rewrote the lane;
      - a lane whose head is already contained in the sprint branch was ff-merged by
        an earlier run that died before recording it: only the state is recorded.

    A lane that integrate itself held (hold_kind in INTEGRATE_HOLD_KINDS) is
    accepted again: the person fixes the cause and re-runs integrate by hand.

    Failure handling: a problem with the main worktree (wrong branch, dirty) halts
    the whole run and leaves the lane as it is. Every other failure either holds
    the lane (HOLD_KIND=...) or, when the sprint branch moved underneath, is
    retryable (RETRYABLE=yes) at most MAX_TRANSIENT times in a row. The run is
    wrapped in an in-progress marker so a run killed from outside is detected and
    resumed at most MAX_INTERRUPTS times."""
    key = a.key
    ctx.accept_rebase_check = bool(getattr(a, "accept_rebase_check", False))  # issue #45
    lane = ctx.lane(key)
    if not lane:
        die(f"lane {key} 不存在")
    op = lane.get("op") or {}
    if op_live(op):
        print("STATUS=busy")
        print(f"REASON=lane {key} 的 {op.get('name')} 正在运行（pid {op.get('pid')}），不要重复启动，等它结束")
        return EXIT_BUSY
    held_by_integrate = lane.get("phase") == "held" and lane.get("hold_kind") in INTEGRATE_HOLD_KINDS
    if op:
        _reap_dead_op(lane)
        if held_by_integrate:
            ctx.save_lane(lane)
        else:
            n = int((lane.get("interrupted") or {}).get("integrate", 0)) + 1
            lane.setdefault("interrupted", {})["integrate"] = n
            if n > MAX_INTERRUPTS:
                _hold(ctx, lane, "interrupted",
                      f"integrate 连续 {n} 次在运行中被打断（会话结束，或命令在前台跑超过了 Bash 的时限；"
                      f"verify_command 太慢？），不再自动重跑；sprint 分支未改动",
                      f"WORKTREE={lane.get('worktree')}")
            ctx.save_lane(lane)
            print(f"NOTE=上次 integrate 在运行中被打断（第 {n} 次），从断点继续")
    stage, _ = lane_stage(ctx, lane)
    if lane.get("phase") not in ("integrating", "conflict") and stage != "ready" and not held_by_integrate:
        die(f"lane {key} 当前阶段 {stage}，只有 worker 回报 ready 的 lane 能合流")
    sb = lane["sprint_branch"]
    head, dirty = main_status(ctx)
    if head != sb:
        die(f"主 worktree 不在 sprint 分支（当前 {head!r}，应为 {sb!r}）")
    if dirty:
        die("主 worktree 不干净，合流前先处理", *[f"DIRTY={d}" for d in dirty[:20]])
    gate = _disk_gate(ctx, "合流先不做（verify_command 要编译）")
    if gate is not None:
        return gate
    if held_by_integrate:
        # a person re-runs it after fixing the cause: start counting afresh
        lane.pop("interrupted", None)
        lane.pop("retries", None)

    def body():
        try:
            return _integrate(ctx, lane)
        except SystemExit as e:
            if isinstance(e.code, str):  # git(check=True) failed: its text never reached stdout
                _hold(ctx, lane, "git-error", e.code.replace("STATUS=halt\nREASON=", "").strip()[:500],
                      f"WORKTREE={lane.get('worktree')}")
            raise
        except Exception as e:  # noqa: BLE001 — anything unexpected parks the lane, never loops
            log = _error_log(ctx, key, e)
            extra = [f"WORKTREE={lane.get('worktree')}"] + ([f"ERROR_LOG={log}"] if log else [])
            if _ff_done(ctx, lane):
                # issue #52: the merge went through, only its bookkeeping failed. Record it
                # now (the already-merged branch of _integrate) instead of holding the lane.
                print(f"NOTE=已经 ff 进 sprint 分支，之后的记录步骤出错（{e!r}）"[:400] + "，现在补记")
                if log:
                    print(f"ERROR_LOG={log}")
                try:
                    return _integrate(ctx, lane)
                except Exception as e2:  # noqa: BLE001
                    _hold(ctx, lane, "error", f"已经 ff 进 sprint 分支，补记也没成功：{e2!r}"[:500], *extra)
            _hold(ctx, lane, "error", f"integrate 内部错误：{e!r}"[:500], *extra)

    return _run_op(ctx, lane, "integrate", body)


def _transient(ctx, lane, reason: str):
    """A failure caused by the sprint branch moving under the merge: a re-run
    re-bases and normally succeeds. Repeated in a row, it is not transient."""
    n = int(lane.get("retries") or 0) + 1
    lane["retries"] = n
    if n >= MAX_TRANSIENT:
        lane.pop("retries", None)
        _hold(ctx, lane, "retry-limit", f"{reason}（连续 {n} 次）", f"WORKTREE={lane.get('worktree')}")
    lane["phase"] = "integrating"
    ctx.save_lane(lane)
    die(reason, "RETRYABLE=yes")


def _verify_disk_full(ctx, lane, wt: Path, what: str, output: str, block: str):
    """build-verify / verify_command failed: if it was the disk, don't hold the
    lane as a code failure (issue #31). It stays `integrating` and is merged
    again once there is room; after MAX_DISK_RETRIES such failures it is held
    with hold_kind=disk. Returns None when the failure doesn't look like ENOSPC."""
    m = ENOSPC_RE.search(output or "")
    ds = disk_state(ctx)
    if not m and ds["ok"]:
        return None
    why = f"输出里有「{m.group(0)}」" if m else f"磁盘余量低于阈值：{disk_text(ds)}"
    n = int(lane.get("disk_verify_failures") or 0) + 1
    lane["disk_verify_failures"] = n
    lane.setdefault("notes", []).append(f"{what} failed on a full disk ({n})")
    if n > MAX_DISK_RETRIES:
        lane.pop("disk_verify_failures", None)
        _hold(ctx, lane, "disk", f"{what}连续 {n} 次因磁盘写满失败（{why}）；sprint 分支未改动",
              f"WORKTREE={wt}", f"{block}<<", output, ">>")
    lane["phase"] = "integrating"
    ctx.save_lane(lane)
    print("STATUS=disk-full")
    print(f"REASON={what}因磁盘写满失败（{why}），不算代码问题；sprint 分支未改动，余量回来后重新合流")
    print(f"WORKTREE={wt}")
    print(f"{block}<<")
    print(output)
    print(">>")
    return EXIT_DISK


def _integrate(ctx, lane):
    key = lane["key"]
    sb = lane["sprint_branch"]
    wt = Path(lane["worktree"])
    branch = lane["branch"]
    if not git(["rev-parse", "--verify", "--quiet", f"refs/heads/{branch}"], cwd=ctx.root).stdout.strip():
        _hold(ctx, lane, "branch-missing", f"lane 分支 {branch} 不存在", f"WORKTREE={wt}")
    if not wt.is_dir():
        _hold(ctx, lane, "worktree-missing", f"lane worktree {wt} 不存在")
    lane_head = git(["rev-parse", branch], cwd=ctx.root, check=True).stdout.strip()
    sprint_head = git(["rev-parse", sb], cwd=ctx.root, check=True).stdout.strip()

    # Recovery: already fast-forwarded by an earlier run. The lane must carry its
    # own commits; an empty lane falls through and build-verify rejects it.
    own_commits = lane_head not in (lane.get("base"), lane.get("onto"))
    if own_commits and not _rebase_in_progress(wt) and _is_ancestor(ctx, lane_head, sprint_head):
        rc, bv_out = _build_verify(ctx, lane, wt)
        lane["phase"] = "merged"
        lane["merged_head"] = lane_head
        lane["merged_at"] = now_iso()
        lane["conflict_files"] = []
        lane.setdefault("notes", []).append("integrate recovered an already-merged lane")
        lane.pop("retries", None)
        lane.pop("hold_kind", None)
        lane.pop("hold_reason", None)
        lane.pop("repair", None)
        ctx.save_lane(lane)
        if lane.get("pre_ff"):
            _after_ff(ctx, lane, lane["pre_ff"])
        if rc != 0:
            print("WARN=补记时 build-verify 未通过；代码已在 sprint 分支上，请人工核对 BUILD_VERIFY 段")
        _print_merged(ctx, lane, bv_out, recovered=True)
        return 0

    if _rebase_in_progress(wt):
        remaining = _drive_rebase(ctx, wt, lane)
        if remaining:
            return _emit_conflict(ctx, lane, wt, remaining)
    else:
        wd = [ln for ln in git(["status", "--porcelain", "-uall"], cwd=wt).stdout.splitlines() if ln.strip()]
        if wd:
            _hold(ctx, lane, "lane-dirty", "lane worktree 不干净（有未提交或未跟踪的文件），sprint 分支未改动",
                  f"WORKTREE={wt}", *[f"DIRTY={d}" for d in wd[:20]])
        if not _is_ancestor(ctx, sprint_head, branch):
            lane["phase"] = "integrating"
            lane["onto"] = sprint_head
            lane["rebased"] = True
            # the lane's own commits as the worker left them: spec / codex report
            # cite these hashes, _record_rewrites maps them after the rebase (issue #25)
            lane.setdefault("orig_head", lane_head)
            # issue #35: numbers another lane took first move behind them before the rebase
            lane_head = _renumber_sequences(ctx, lane, wt, sprint_head, lane_head)
            # the lane as this rebase found it: _check_ledger compares per FU against it
            lane["rebase_from"] = lane_head
            # a new rebase is checked again, even after a person fixed an earlier one
            lane.pop("ledger_hold_head", None)
            tags = harness_tags(ctx).get(key, set())
            temps = []
            for t in CARRY_TAGS:
                if t not in tags:
                    continue
                sha = git(["rev-parse", f"refs/tags/harness/{key}/{t}^{{commit}}"], cwd=ctx.root).stdout.strip()
                if _is_ancestor(ctx, sha, sprint_head):
                    continue  # already on the sprint branch, nothing to carry
                tb = f"super-harness-tmp/{key}/{t}"
                git(["branch", "-f", tb, sha], cwd=ctx.root, check=True)
                temps.append([t, tb])
            lane["carry"] = temps
            ctx.save_lane(lane)
            rb = git(["-c", "core.hooksPath=/dev/null", "rebase", "--update-refs", sprint_head],
                     cwd=wt, env=_git_env())
            if rb.returncode != 0 and not _rebase_in_progress(wt):
                for _t, tb in temps:
                    git(["branch", "-D", tb], cwd=ctx.root)
                lane["carry"] = []
                _hold(ctx, lane, "rebase", f"git rebase 没能启动：{(rb.stderr or rb.stdout).strip()[:300]}",
                      f"WORKTREE={wt}")
            remaining = _drive_rebase(ctx, wt, lane)
            if remaining:
                return _emit_conflict(ctx, lane, wt, remaining)
        else:
            # Already based on the sprint head: no rewrite, so the base is the
            # merge-base — recorded once and never recomputed on a re-run.
            if not lane.get("onto"):
                lane["onto"] = git(["merge-base", sprint_head, branch], cwd=ctx.root, check=True).stdout.strip()
                lane["rebased"] = False
            lane["phase"] = "integrating"
            ctx.save_lane(lane)

    # finalize
    sprint_head = git(["rev-parse", sb], cwd=ctx.root, check=True).stdout.strip()
    if not _is_ancestor(ctx, sprint_head, branch):
        _transient(ctx, lane, "rebase 结束后分支仍未基于 sprint 分支最新提交（sprint 分支在合流期间被改动？）重跑 integrate")
    if lane.get("rebased") and lane.get("onto") and lane["onto"] != sprint_head \
            and _is_ancestor(ctx, lane["onto"], sprint_head):
        # issue #36: the lane was rebased by hand (the merge-fix agent) onto a newer
        # sprint head than the one integrate recorded; the ledger check, the start
        # tag and the rewrite table compare against the base the lane really has
        lane.setdefault("notes", []).append(f"onto moved {lane['onto'][:12]} → {sprint_head[:12]} (rebased by hand)")
        print(f"NOTE=lane 被手工 rebase 到了更新的 sprint 分支提交上，合流记录的起点从 {lane['onto'][:12]} 改成 {sprint_head[:12]}")
        lane["onto"] = sprint_head
        ctx.save_lane(lane)
    onto = lane["onto"]
    for t, tb in lane.get("carry", []):
        sha = git(["rev-parse", "--verify", "--quiet", f"refs/heads/{tb}"], cwd=ctx.root).stdout.strip()
        if sha:
            git(["tag", "-f", f"harness/{key}/{t}", sha], cwd=ctx.root, check=True)
            git(["branch", "-D", tb], cwd=ctx.root)
    lane["carry"] = []
    if lane.get("rebased") and _is_ancestor(ctx, onto, branch) and \
            git(["rev-parse", branch], cwd=ctx.root).stdout.strip() != onto:
        git(["tag", "-f", f"harness/{key}/start", onto], cwd=ctx.root, check=True)
    lane["conflict_files"] = []
    lane["phase"] = "integrating"
    ctx.save_lane(lane)
    _check_ledger(ctx, lane, wt)
    _check_ticket_tree(ctx, lane, wt)
    _submodule_check(ctx, lane, wt)
    # issue #45: what the rebase changed inside the story's commits, the project's
    # merge hook, and the worker's word on B1's verification (read by _run_verify)
    _rebase_changes(ctx, lane, wt)
    _integrate_hook(ctx, lane, wt, sprint_head)
    wv = _worker_verify(ctx, lane)
    if wv:
        lane["worker_verify"] = wv
    else:
        lane.pop("worker_verify", None)
    ctx.save_lane(lane)

    rc, bv_out = _build_verify(ctx, lane, wt)
    if rc != 0:
        r = _verify_disk_full(ctx, lane, wt, "rebase 后的 build-verify ", bv_out, "BUILD_VERIFY")
        if r is not None:
            return r
        lane["phase"] = "held"
        lane["hold_reason"] = "合流 rebase 后 build-verify 不通过"
        lane["hold_kind"] = "build-verify"
        _verify_log(ctx, lane, "build-verify", bv_out)
        ctx.save_lane(lane)
        print("STATUS=halt")
        print("REASON=rebase 后在 lane worktree 内重跑 build-verify 不通过；sprint 分支未改动")
        print("HOLD_KIND=build-verify")
        print(f"WORKTREE={wt}")
        print("BUILD_VERIFY<<")
        print(bv_out)
        print(">>")
        return 1
    _import_spec_decisions_lane(ctx, lane)
    _check_mutual_defers(ctx, lane, wt)
    verify = _run_verify(ctx, lane, wt)
    if verify["status"] == "env-failed":
        _hold(ctx, lane, "verify-env", verify["detail"] + "；sprint 分支未改动", f"WORKTREE={wt}",
              "ENV_OUTPUT<<", verify["output"], ">>")
    if verify["status"] == "failed":
        r = _verify_disk_full(ctx, lane, wt, "合流验证（verify_command）", verify["output"], "VERIFY_OUTPUT")
        if r is not None:
            return r
        lane["phase"] = "held"
        lane["hold_kind"] = "verify"
        lane["hold_reason"] = f"合流后验证不通过（{verify['detail']}）"
        ctx.save_lane(lane)
        print("STATUS=halt")
        print(f"REASON={lane['hold_reason']}；sprint 分支未改动")
        print("HOLD_KIND=verify")
        print("VERIFY=failed")
        print(f"WORKTREE={wt}")
        if verify.get("log"):
            print(f"VERIFY_LOG={verify['log']}")
        print(f"REPAIR_LEFT={max(0, MAX_REPAIRS - int(lane.get('repairs') or 0))}")
        print(f"HINT=交给 worker 修：superh.py resume {key} --note \"<要点>\"，再 launch；"
              f"或者在 lane worktree 里修好并 commit，然后重跑 superh.py integrate {key}")
        print("VERIFY_OUTPUT<<")
        print(verify["output"])
        print(">>")
        return 1
    lane.pop("hold_kind", None)
    lane.pop("hold_reason", None)
    lane.pop("disk_verify_failures", None)
    lane["verify_result"] = verify["status"]
    if verify["status"] == "skipped-unset" and verify.get("why") == "worker-incomplete":
        note = (lane.get("worker_verify") or {}).get("note") or "没写明"
        print(f"WARN=worker 回报 B1 的验证没跑完（{note[:300]}），parallel.yaml 没配 verify_command，"
              "合流时没有补跑；看板上标着这一路，epic retro 前要补测")
    _sync_flaky_spec(ctx, lane, wt)
    if lane.get("rebased") and lane.get("orig_head"):
        # last step before the ff: a held / retried integrate never leaves a
        # table behind that a later rebase would make stale
        _record_rewrites(ctx, lane, wt)
    pre_ff = git(["rev-parse", "HEAD"], cwd=ctx.root).stdout.strip()
    lane["pre_ff"] = pre_ff   # the recovery branch needs it for the submodule steps
    ctx.save_lane(lane)
    mr = git(["merge", "-q", "--ff-only", branch], cwd=ctx.root)
    if mr.returncode != 0:
        # integrating stays routable: the next tick sends it back here and the
        # rebase step re-bases onto whatever moved the sprint branch.
        _transient(ctx, lane, f"ff 合并失败（重跑 integrate 会重新 rebase）：{mr.stderr.strip()[:300]}")
    lane["phase"] = "merged"
    lane.pop("retries", None)
    lane["merged_head"] = git(["rev-parse", "HEAD"], cwd=ctx.root).stdout.strip()
    lane["merged_at"] = now_iso()
    lane.pop("repair", None)
    ctx.save_lane(lane)
    _after_ff(ctx, lane, pre_ff)
    _print_merged(ctx, lane, bv_out, verify=verify["status"])
    return 0


def _error_log(ctx, key: str, e: BaseException) -> Path | None:
    """The traceback of an unexpected integrate error (issue #52: only a cut-off
    repr reached the dispatcher)."""
    path = ctx.logs / f"{key}.integrate-error-{datetime.datetime.now().strftime('%Y%m%dT%H%M%S')}.log"
    try:
        write_atomic(path, "".join(traceback.format_exception(type(e), e, e.__traceback__)))
        return path
    except OSError:
        return None


def _after_ff(ctx, lane, pre_ff: str):
    """Steps after the ff. The merge itself is done and recorded: whatever goes
    wrong here is a warning, never a held lane (issue #52)."""
    try:
        _after_ff_submodules(ctx, lane, pre_ff, lane["merged_head"])
    except Exception as e:  # noqa: BLE001
        log = _error_log(ctx, lane["key"], e)
        print(f"WARN=已经合入 sprint 分支，合入之后的子模块步骤出错：{e!r}"[:400] + (f"，调用栈在 {log}" if log else "")
              + "；postmerge 会检查子模块检出")


def _ff_done(ctx, lane) -> bool:
    """The lane's own commits are already on the sprint branch."""
    head = git(["rev-parse", "--verify", "--quiet", f"refs/heads/{lane['branch']}"], cwd=ctx.root).stdout.strip()
    return bool(head) and head not in (lane.get("base"), lane.get("onto")) and _is_ancestor(ctx, head, lane["sprint_branch"])


# -------------------------------------------------------------- decisions inbox
#
# issue #17: a lane that hits an intent gap no longer stops and waits for the
# user. The worker picks the recommended reading (answer-policy.md), writes it
# into the spec, and the decision lands here as `pending`. The user confirms in
# bulk or overrides one; an override resets that lane to the commit before the
# decision and re-runs it with the new answer. decisions.json is shared by the
# workers (`reopen`), the dispatcher (`decide`, `resume`) and the user
# (`confirm`, `override`); every write goes through one flock.

DECISIONS_FILE = "decisions.json"


def load_decisions(ctx) -> dict:
    d = read_json(ctx.state / DECISIONS_FILE)
    if not isinstance(d, dict) or not isinstance(d.get("items"), list):
        d = {"next_id": 1, "items": []}
    d.setdefault("next_id", len(d["items"]) + 1)
    return d


@contextmanager
def _decisions_txn(ctx):
    """Read-modify-write decisions.json under its flock. An exception inside the
    block leaves the file untouched."""
    with _guard(ctx, ".decisions.guard"):
        d = load_decisions(ctx)
        yield d
        write_json(ctx.state / DECISIONS_FILE, d)


def _new_decisions(ctx, key, items, kind, **extra) -> list:
    out = []
    with _decisions_txn(ctx) as d:
        for it in items:
            rec = {"id": f"D{d['next_id']}", "key": key, "kind": kind, "status": "pending",
                   "question": str(it.get("question") or "").strip(),
                   "options": [str(o) for o in (it.get("options") or [])],
                   "chosen": str(it.get("chosen") or "").strip(),
                   "why": str(it.get("why") or "").strip(),
                   "created_at": now_iso()}
            rec.update(extra)
            d["next_id"] += 1
            d["items"].append(rec)
            out.append(rec)
    return out


def _update_decisions(ctx, ids, **fields):
    with _decisions_txn(ctx) as d:
        for rec in d["items"]:
            if rec["id"] in ids:
                rec.update(fields)


def _drop_decisions(ctx, ids):
    with _decisions_txn(ctx) as d:
        d["items"] = [r for r in d["items"] if r["id"] not in ids]


def _read_decision_items(path: str) -> list:
    """`--decisions-file`: a JSON list of {question, chosen, options?, why?}."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        die(f"读不了 decisions 文件 {path}：{e}")
    if isinstance(data, dict):
        data = data.get("items") or data.get("decisions") or [data]
    if not isinstance(data, list) or not data:
        die("decisions 文件要是一个非空的 JSON 列表，每项至少有 question 和 chosen")
    for i, it in enumerate(data, 1):
        if not isinstance(it, dict) or not str(it.get("question") or "").strip() or not str(it.get("chosen") or "").strip():
            die(f"decisions 文件第 {i} 项缺 question 或 chosen")
        if it.get("options") is not None and not isinstance(it["options"], list):
            die(f"decisions 文件第 {i} 项的 options 要是列表")
    return data


def _audit_suffix_decisions(ctx, key, misses, attempt):
    """issue #21: a dispatch without the harness suffix goes to the inbox instead of
    holding the lane. Its result passed build-verify; what can be wrong is a choice
    the subagent made (or a question it stopped on) without the answer policy."""
    have = {(r.get("attempt"), r.get("question")) for r in load_decisions(ctx)["items"]
            if r["key"] == key and r.get("kind") == "audit"}
    items = []
    for m in misses:
        q = (f"{m['stage']} 的子 agent（{m['description'] or '无描述'}）派发时没带 harness 后缀，拿不到代答政策和项目语境"
             f"（prompt {m['length']} 字，结尾「{m['tail']}」）。它遇到拍板题可能停下，也可能自己定了却没记下来。要不要补跑这一步？")
        if (attempt, q) in have:
            continue
        where = {"B3": "spec 的 follow-up review 记录", "B2.3": "spec 的 Codex Review Handling 段"}.get(m["stage"], "spec 的 Auto Run Result")
        items.append({"question": q, "options": ["不补跑，照常合入", "补跑这一步"],
                      "chosen": f"不补跑，照常合入。请看{where}，有没有该问没问、或者自己定了没写理由的地方",
                      "why": "build-verify 只核对产物，查不出子 agent 有没有拿到代答政策"})
    recs = _new_decisions(ctx, key, items, "audit", stage=misses[0]["stage"], attempt=attempt) if items else []
    if recs:
        print(f"DECISION_IDS={','.join(r['id'] for r in recs)}")
    return recs


def _confirm_ref(it) -> str:
    if it.get("ref"):
        return it["ref"]
    norm = re.sub(r"\s+", " ", it.get("text") or "").strip()
    return "h:" + hashlib.sha1(norm.encode("utf-8")).hexdigest()[:10]


def _import_spec_decisions(ctx, key, spec_path: Path, spec_rel: str = "") -> tuple[list, int]:
    """issue #24: trade-offs the worker settled itself and listed in the spec for
    the user to confirm go into the inbox (kind `spec`). Idempotent: an item is
    recognized by its `[C-n]` id, or by its text when it has none. Returns
    (new records, number of items in the spec)."""
    try:
        items = _harness_spec_mod().spec_confirm_items(str(spec_path))
    except (ImportError, AttributeError):
        return [], 0
    if not items:
        return [], 0
    new = []
    with _decisions_txn(ctx) as d:
        recs = {r.get("spec_ref"): r for r in d["items"] if r["key"] == key and r.get("kind") == "spec"}
        known = {ref: r["id"] for ref, r in recs.items()}
        for it in items:
            ref = _confirm_ref(it)
            if ref in known:
                # issue #27: a row imported before it listed 备选 gets them now
                old = recs.get(ref)
                if old is not None and not old.get("options") and it.get("options"):
                    old["options"] = list(it["options"])
                continue
            merged = it.get("merged_into")
            if merged and merged.startswith("C-"):
                merged = known.get(merged, merged)
            rec = {"id": f"D{d['next_id']}", "key": key, "kind": "spec", "status": "pending",
                   "question": it["question"] or it["text"],
                   "options": list(it.get("options") or []),
                   "chosen": it["chosen"] or "按 spec 里写的做法（worker 已按它实现）",
                   "why": it["why"], "spec_ref": ref, "spec": spec_rel or str(spec_path),
                   "section": it.get("section", ""), "stage": "spec", "created_at": now_iso()}
            if merged:
                rec["merged_into"] = merged
            d["next_id"] += 1
            d["items"].append(rec)
            known[ref] = rec["id"]
            new.append(rec)
    return new, len(items)


def _import_spec_decisions_lane(ctx, lane):
    if not lane or not lane.get("worktree"):
        return []
    wt = Path(lane["worktree"])
    rel = _lane_spec(ctx, lane["key"], wt) if wt.is_dir() else None
    if not rel:
        return []
    new, n = _import_spec_decisions(ctx, lane["key"], wt / rel, rel)
    if new:
        print(f"SPEC_DECISIONS_IMPORTED={','.join(r['id'] for r in new)}")
    if n:
        print(f"SPEC_DECISIONS={n}")
    return new


def cmd_spec_decisions(ctx, a):
    """Import a spec's 待用户确认 items into the inbox (inline mode B4, or by hand)."""
    if a.spec:
        path = Path(a.spec).resolve()
    else:
        top = git(["rev-parse", "--show-toplevel"]).stdout.strip() or str(ctx.root)
        rel = _harness_spec_mod().find_story_md(a.key, top, ctx.artifacts_rel())
        if not rel:
            die(f"没找到 {a.key} 的 spec（{Path(top) / ctx.artifacts_rel()}），用 --spec 指定")
        path = Path(top) / rel
    if not path.is_file():
        die(f"spec 不存在：{path}")
    try:
        rel = str(path.relative_to(ctx.root))
    except ValueError:
        rel = str(path)
    new, n = _import_spec_decisions(ctx, a.key, path, rel)
    total = [r for r in load_decisions(ctx)["items"] if r["key"] == a.key and r.get("kind") == "spec"]
    print("STATUS=ok")
    print(f"IMPORTED={','.join(r['id'] for r in new)}")
    print(f"SPEC_ITEMS={n}")
    print(f"INBOX_ITEMS={len(total)}")
    if n != len(total):
        print(f"WARN=spec 里列了 {n} 条待确认，收件箱里这条 story 有 {len(total)} 条：spec 改过条目文字，"
              "或者删掉了条目；用 superh.py decisions --all 核对")
    return 0


# ---------------------------------------------------------------- spec reopen
#
# `reopen` (worker), `resume` (dispatcher) and `override` (user) all end the same
# way: write the answers into the halted spec, flip its status back to where
# bmad-build-auto resumes, commit, and keep harness-state's view consistent
# (followup-start moves onto the new commit, so "HEAD moved past followup-start"
# still means "B3 ran"). A spec that was still uncommitted when bmad-build-auto
# halted is committed as-is first: that commit is the point an override resets to.

def _today() -> str:
    return datetime.date.today().isoformat()


def _wt_dirty(wt: Path) -> list:
    return [ln for ln in git(["status", "--porcelain", "-uall"], cwd=wt).stdout.splitlines() if ln.strip()]


_C_ESCAPES = {"a": 7, "b": 8, "t": 9, "n": 10, "v": 11, "f": 12, "r": 13, '"': 34, "\\": 92}


def _unquote_c(p: str) -> str:
    """A path git printed C-quoted ("...\\351\\241\\265...") back to the real name.
    git() passes core.quotePath=false, so this only matters for output that did not
    come through it (issue #47)."""
    if len(p) < 2 or not (p.startswith('"') and p.endswith('"')):
        return p
    body, out, i = p[1:-1], bytearray(), 0
    while i < len(body):
        c = body[i]
        if c == "\\" and i + 1 < len(body):
            n = body[i + 1]
            if n in "01234567" and re.match(r"[0-7]{3}", body[i + 1:i + 4]):
                out.append(int(body[i + 1:i + 4], 8) & 0xFF)
                i += 4
                continue
            if n in _C_ESCAPES:
                out.append(_C_ESCAPES[n])
                i += 2
                continue
        out += c.encode("utf-8", "surrogateescape")
        i += 1
    return out.decode("utf-8", "replace")


def _porcelain_path(ln: str) -> str:
    p = ln[3:].strip()
    if p.startswith('"'):
        # quoted (possibly a rename "a" -> "b"): split on the arrow outside quotes
        m = re.match(r'^("(?:[^"\\]|\\.)*"|[^"]\S*) -> (.*)$', p)
        if m:
            p = m.group(2)
    elif " -> " in p:
        p = p.split(" -> ", 1)[1]
    return _unquote_c(p.strip())


def _lane_spec(ctx, key, wt: Path):
    rel = _harness_spec_mod().find_story_md(key, wt, ctx.artifacts_rel())
    return rel if rel and _bmad().is_build_record(rel) else None


def _lane_results(ctx, wt: Path) -> list:
    art = ctx.artifacts_rel().rstrip("/")
    if _bmad().is_v7(wt):
        return _harness_spec_mod().build_auto_result_files(f"{wt / art}/")
    try:
        return sorted(f"{art}/{f}" for f in os.listdir(wt / art)
                      if f.startswith("bmad-build-auto-result-") and f.endswith(".md"))
    except OSError:
        return []


def _spec_status_of(path: Path):
    try:
        return _harness_spec_mod().spec_status(str(path))
    except (ImportError, AttributeError):
        return None


_FM_STATUS_RE = re.compile(r"(?m)^(status:[ \t]*)(['\"]?)([^'\"\r\n#]*?)\2([ \t]*(?:#[^\r\n]*)?)(\r?)$")


def _with_status(text: str, status: str) -> str:
    m = re.match(r"^---\r?\n(.*?\r?\n)---\r?\n", text, re.S)
    if not m:
        die("spec 没有 frontmatter，改不了 status")
    fm = m.group(1)
    new_fm, n = _FM_STATUS_RE.subn(
        lambda mm: f"{mm.group(1)}{mm.group(2)}{status}{mm.group(2)}{mm.group(4)}{mm.group(5)}", fm, count=1)
    if n == 0:
        new_fm = fm + f"status: {status}" + ("\r\n" if fm.endswith("\r\n") else "\n")
    return text[:m.start(1)] + new_fm + text[m.end(1):]


def _with_block(text: str, block: str, inside_contract: bool) -> str:
    """Clarifications go at the end of <intent-contract>: bmad-build-auto keeps that
    block verbatim when it re-plans a draft. Notes that are not answers go at the
    end of the file."""
    i = text.rfind("</intent-contract>") if inside_contract else -1
    if i < 0:
        return text.rstrip("\n") + "\n\n" + block.rstrip("\n") + "\n"
    return text[:i].rstrip("\n") + "\n\n" + block.rstrip("\n") + "\n\n" + text[i:]


def _clar_block(title: str, entries) -> str:
    lines = [f"### {title}", ""]
    for e in entries:
        if e.get("question"):
            lines.append(f"- Q: {e['question']}")
            lines.append(f"  A: {e['answer']}" + (f"（{e['tag']}）" if e.get("tag") else ""))
        else:
            lines.append(f"- {e['answer']}" + (f"（{e['tag']}）" if e.get("tag") else ""))
    return "\n".join(lines)


def _default_reopen_status(ctx, key) -> str:
    # B1 halted → re-plan from the clarified contract; B3 (review pass on a built
    # story) halted → back into review, the code is already there
    return "in-review" if "built" in harness_tags(ctx).get(key, set()) else "draft"


def _commit(wt: Path, paths_add, paths_rm, subject: str):
    if paths_add:
        r = git(["add", "--", *paths_add], cwd=wt)
        if r.returncode != 0:
            die(f"git add 失败：{r.stderr.strip()}", f"WORKTREE={wt}")
    if paths_rm:
        r = git(["rm", "-q", "--", *paths_rm], cwd=wt)
        if r.returncode != 0:
            die(f"git rm 失败：{r.stderr.strip()}", f"WORKTREE={wt}")
    if git(["diff", "--cached", "--quiet"], cwd=wt).returncode == 0:
        return None
    r = git(["commit", "-q", "-m", subject], cwd=wt)
    if r.returncode != 0:
        die(f"git commit 失败（pre-commit hook？）：{(r.stderr or r.stdout).strip()[:600]}", f"WORKTREE={wt}")
    return git(["rev-parse", "HEAD"], cwd=wt).stdout.strip()


def _notes_path(ctx, key) -> Path:
    return ctx.lane_path(key, "notes")


def _reopen(ctx, lane, *, title: str, entries, status, subject: str, log_line: str = "",
            keep_status_unless_blocked: bool = False) -> dict:
    """Write `entries` (dicts: question?, answer, tag?, id?) into the lane's spec and
    reopen it. Without a spec (bmad-build-auto halted before creating one) the
    answers go to lanes/<KEY>.notes.json, which the next worker prompt carries
    into the B1 intent, and the halt result file is removed.
    Returns {base, head, spec, status, appendix}."""
    key, wt = lane["key"], Path(lane["worktree"])
    if not wt.is_dir():
        die(f"lane worktree {wt} 不存在")
    if _rebase_in_progress(wt):
        die("lane worktree 正处在 rebase 中（合流冲突），先解决或放弃合流", f"WORKTREE={wt}")
    spec = _lane_spec(ctx, key, wt)
    results = _lane_results(ctx, wt)
    dirty = _wt_dirty(wt)
    # bmad-build-auto's step-04 intent-gap branch saves the reverted attempt as an
    # untracked .patch under the artifacts dir. Left there it dirties the tree
    # (bmad-build-auto refuses to start); committed it fails build-verify. Keep it
    # outside the worktree instead of deleting it.
    art = ctx.artifacts_rel().rstrip("/") + "/"
    moved = []
    for ln in list(dirty):
        p = _porcelain_path(ln)
        if ln.startswith("?? ") and p.endswith((".patch", ".diff")) and \
                (p.startswith(art) or (spec and os.path.dirname(p) == os.path.dirname(spec))):
            dst = ctx.state / "patches" / key / os.path.basename(p)
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(wt / p), str(dst))
            moved.append(str(dst))
            dirty.remove(ln)
    allowed = set(results) | ({spec} if spec else set())
    others = [ln for ln in dirty if _porcelain_path(ln) not in allowed]
    if others:
        die("lane worktree 里除了本 story 的 spec 还有没提交的改动，先处理这些文件（看是不是上次 worker 的半成品）",
            *[f"DIRTY={d}" for d in others[:30]], f"WORKTREE={wt}")
    if not spec and not results:
        die("这一路既没有 spec，也没有 bmad-build-auto-result 文件，没有可以写答复的地方；"
            "worker 还没开始 build 的话直接 retry")
    out = {"spec": spec, "appendix": "", "moved": moved}
    if spec:
        sp = wt / spec
        if any(_porcelain_path(ln) == spec for ln in dirty):
            # keep the halted spec as its own commit: an override resets to it
            _commit(wt, [spec], [], f"docs({key}): record bmad-build-auto halt")
        out["base"] = git(["rev-parse", "HEAD"], cwd=wt).stdout.strip()
        cur = _spec_status_of(sp)
        if keep_status_unless_blocked and cur != "blocked" and not status:
            target = cur
        else:
            target = status or _default_reopen_status(ctx, key)
        text = sp.read_text(encoding="utf-8")
        if entries:
            text = _with_block(text, _clar_block(title, entries), inside_contract=True)
        if log_line:
            text = _with_block(text, f"### Harness resume（{_today()}）\n\n- {log_line}", inside_contract=False)
        if target and target != cur:
            text = _with_status(text, target)
        write_atomic(sp, text)
        if target and target != cur and _bmad().is_v7(wt):
            # `mark` also clears blocked_at / blocked_reason, which 7.x reads as blocked
            _bmad().mark(wt, key, target)
        tracked_results = [r for r in results if git(["ls-files", "--error-unmatch", "--", r], cwd=wt).returncode == 0]
        for r in results:
            if r not in tracked_results:
                (wt / r).unlink(missing_ok=True)
        head = _commit(wt, [spec], tracked_results, subject)
        out["status"] = target
    else:
        out["base"] = git(["rev-parse", "HEAD"], cwd=wt).stdout.strip()
        notes = read_json(_notes_path(ctx, key)) or {"entries": []}
        drop = {e.get("id") for e in entries if e.get("id")} | {e.get("replaces") for e in entries if e.get("replaces")}
        notes["entries"] = [e for e in notes.get("entries", []) if e.get("id") not in drop] + list(entries)
        write_json(_notes_path(ctx, key), notes)
        tracked_results = [r for r in results if git(["ls-files", "--error-unmatch", "--", r], cwd=wt).returncode == 0]
        for r in results:
            if r not in tracked_results:
                (wt / r).unlink(missing_ok=True)
        head = _commit(wt, [], tracked_results, f"chore({key}): clear bmad-build-auto halt result for resume")
        out["status"] = None
        out["appendix"] = _clarifications_text(notes["entries"])
    out["head"] = head or git(["rev-parse", "HEAD"], cwd=wt).stdout.strip()
    tags = harness_tags(ctx).get(key, set())
    # only while B3 still has to run: a spec left `done` means B3 already ran, and
    # moving the tag onto HEAD would make harness-state dispatch it again
    if "followup-start" in tags and "followup" not in tags and head and out.get("status") and \
            not _bmad().is_built(out["status"]):
        git(["tag", "-f", f"harness/{key}/followup-start", head], cwd=wt)
        out["moved_tag"] = f"harness/{key}/followup-start"
    return out


def _clarifications_text(entries) -> str:
    if not entries:
        return ""
    lines = ["## 已确认的答复", ""]
    for e in entries:
        if e.get("question"):
            lines.append(f"- Q: {e['question']}")
            lines.append(f"  A: {e['answer']}" + (f"（{e['tag']}）" if e.get("tag") else ""))
        else:
            lines.append(f"- {e['answer']}")
    return "\n".join(lines)


def _print_reopened(info):
    print("STATUS=ok")
    if info.get("spec"):
        print(f"SPEC={info['spec']}")
        print(f"SPEC_STATUS={info.get('status')}")
    print(f"BASE={info.get('base', '')}")
    print(f"HEAD={info.get('head', '')}")
    if info.get("moved_tag"):
        print(f"MOVED_TAG={info['moved_tag']}")
    for m in info.get("moved") or []:
        print(f"MOVED_PATCH={m}（bmad-build-auto 停下时保存的尝试改动，挪出 worktree 保存）")
    if info.get("appendix"):
        print("INTENT_APPENDIX<<")
        print(info["appendix"])
        print(">>")


def _in_lane_worktree(lane) -> bool:
    top = git(["rev-parse", "--show-toplevel"]).stdout.strip()
    try:
        return bool(top) and Path(top).resolve() == Path(lane["worktree"]).resolve()
    except OSError:
        return False


def cmd_reopen(ctx, a):
    """Worker-side (pipeline.md §3.3): bmad-build-auto halted on something the
    worker may settle by itself — an intent gap with a recommended reading
    (--decisions-file), or a transient verification failure (--kind transient).
    Writes it into the spec, commits, records the decisions as pending."""
    key = a.key
    lane = ctx.lane(key)
    if not lane:
        die(f"lane {key} 不存在")
    if lane.get("phase") != "launched":
        die(f"lane {key} phase={lane.get('phase')}：reopen 只给正在运行的 worker 用；调度者和用户用 resume")
    if not _in_lane_worktree(lane):
        die(f"reopen 要在这一路的 worktree（{lane['worktree']}）里执行")
    kind = a.kind or ("decision" if a.decisions_file else "transient")
    items = _read_decision_items(a.decisions_file) if a.decisions_file else []
    if kind == "decision":
        if not items:
            die("--kind decision 需要 --decisions-file")
        if ctx.config.get("decision_mode") != "proceed":
            die("parallel.yaml 的 decision_mode 是 ask：不按推荐项续跑，按 pipeline.md §3 回报 blocked")
    counts_path = ctx.lane_path(key, "reopen")
    counts = read_json(counts_path) or {}
    used = int(counts.get(kind, 0))
    if used >= REOPEN_LIMITS[kind]:
        die(f"本 story 已经 reopen（{kind}）{used} 次，到上限了，按 pipeline.md §3 回报 blocked")
    stage = "B3" if "built" in harness_tags(ctx).get(key, set()) else "B1"
    recs = _new_decisions(ctx, key, items, "intent-gap", stage=stage, attempt=lane.get("attempts"),
                          why_reopen=a.why) if items else []
    ids = [r["id"] for r in recs]
    entries = [{"id": r["id"], "question": r["question"], "answer": r["chosen"],
                "tag": f"{r['id']}，按推荐项代答，待确认"} for r in recs]
    try:
        info = _reopen(ctx, lane, title=f"Clarifications（{_today()}，按推荐项代答，待确认）", entries=entries,
                       status=a.status, subject=f"docs({key}): " + (f"按推荐项代答 {', '.join(ids)}（待确认）" if ids
                                                                     else f"reopen spec: {a.why[:60]}"),
                       log_line="" if ids else a.why)
    except SystemExit:
        if ids:
            _drop_decisions(ctx, ids)
        raise
    if ids:
        _update_decisions(ctx, ids, base=info["base"], commit=info["head"], reopen_status=info.get("status"),
                          no_spec=not info.get("spec"), spec=info.get("spec"))
    counts[kind] = used + 1
    write_json(counts_path, counts)
    _print_reopened(info)
    if ids:
        print(f"DECISION_IDS={','.join(ids)}")
    print(f"REOPEN_LEFT={REOPEN_LIMITS[kind] - used - 1}")
    print("NEXT=重新调 harness-state.py，按 pipeline.md §0.B 切入")
    return 0


def _resume_repair(ctx, lane, a):
    """issue #61: a lane whose merge verification failed goes back to a worker. The spec
    stays done; the next worker prompt carries the failure, the log and the note, and
    integrate runs verify_command again whatever verify_when says."""
    key, kind = lane["key"], lane["hold_kind"]
    n = int(lane.get("repairs") or 0)
    if n >= MAX_REPAIRS:
        die(f"lane {key} 合流验证失败后已经让 worker 修过 {n} 次（上限 {MAX_REPAIRS}），需要人处理",
            f"WORKTREE={lane.get('worktree')}", f"VERIFY_LOG={lane.get('verify_log') or ''}")
    wt = Path(lane["worktree"])
    if not wt.is_dir():
        die(f"worktree {wt} 不存在")
    dirty = _wt_dirty(wt)
    if dirty:
        die("lane worktree 里有没提交的改动，可能有人正在里面修，先提交或清理", f"WORKTREE={wt}", *[f"DIRTY={d}" for d in dirty[:20]])
    notes = [x.strip() for x in (a.note or []) if x and x.strip()]
    lane["repairs"] = n + 1
    lane["repair"] = {"kind": kind, "reason": lane.get("hold_reason") or "", "log": lane.get("verify_log") or "",
                      "notes": notes, "head": git(["rev-parse", "HEAD"], cwd=wt).stdout.strip(), "at": now_iso()}
    lane["phase"] = "prepared"
    lane.pop("hold_reason", None)
    lane.pop("hold_kind", None)
    lane.setdefault("notes", []).append(f"resume after held ({kind}): worker repairs the merge verification (#{n + 1})")
    ctx.save_lane(lane)
    print("STATUS=ok")
    print(f"REPAIR={kind} {n + 1}/{MAX_REPAIRS}")
    print(f"VERIFY_LOG={lane.get('verify_log') or ''}")
    print("NEXT=launch（worker 修完回报 ready 之后照常 integrate）")
    return 0


def cmd_resume(ctx, a):
    """Dispatcher / user: a lane stopped for a person, the person decided. Write the
    decision into the spec, commit, move followup-start, requeue (issue #17 ③)."""
    key = a.key
    lane = ctx.lane(key)
    if not lane:
        die(f"lane {key} 不存在")
    stage, _ = lane_stage(ctx, lane)
    if lane.get("phase") == "held" and lane.get("hold_kind") in REPAIR_KINDS:
        return _resume_repair(ctx, lane, a)
    if stage not in ("blocked", "failed", "quota", "crashed") or lane.get("phase") in ("merged", "conflict", "integrating", "held"):
        die(f"lane {key} 阶段 {stage}（phase={lane.get('phase')}）：resume 只用于 worker 停下的 lane"
            + ("；held 的按看板「接手」一行处理" if lane.get("phase") == "held" else ""))
    notes = [n.strip() for n in (a.note or []) if n and n.strip()]
    if not notes:
        die("resume 需要 --note \"<决定>\"（可以写多条）")
    info = _reopen(ctx, lane, title=f"Clarifications（{_today()}，用户决定）",
                   entries=[{"answer": n} for n in notes], status=a.status,
                   subject=f"docs({key}): 记录用户决定，续跑", keep_status_unless_blocked=True)
    _print_orphans(Path(lane["worktree"]))
    lane["phase"] = "prepared"
    lane.pop("hold_reason", None)
    lane.pop("hold_kind", None)
    lane.setdefault("notes", []).append(f"resume after {stage}: " + " / ".join(notes)[:300])
    ctx.save_lane(lane)
    _print_reopened(info)
    return 0


def cmd_decide(ctx, a):
    """Dispatcher-side record-only entry: a choice the dispatcher made itself
    (answer-policy recommended option) instead of asking the user."""
    if a.key != "-" and not any(s["key"] == a.key for s in parse_sprint(ctx.sprint_file())[0]):
        die(f"{a.key} 不是 sprint-status.yaml 里的 story（调度层面的决定用 -）")
    recs = _new_decisions(ctx, a.key, [{"question": a.question, "chosen": a.chosen, "options": a.option or [],
                                        "why": a.why}], "dispatcher")
    print("STATUS=ok")
    print(f"DECISION_ID={recs[0]['id']}")
    return 0


def _options_label(r) -> str:
    """spec rows list only the readings the worker did not take (备选); the other
    kinds list every option, the chosen one included."""
    return "备选" if r.get("kind") == "spec" else "选项"


def _pending(ctx):
    return [r for r in load_decisions(ctx)["items"] if r.get("status") == "pending"]


def cmd_decisions(ctx, a):
    items = load_decisions(ctx)["items"]
    if not a.all:
        items = [r for r in items if r.get("status") == "pending"]
    if a.json:
        print(json.dumps(items, ensure_ascii=False, indent=2))
        return 0
    if not items:
        print("收件箱是空的。" if a.all else "没有待确认的决定。")
        return 0
    for r in items:
        where = "调度" if r["key"] == "-" else f"{r['key']} {r.get('stage', '')}".strip()
        print(f"{r['id']} [{r['status']}] {where}")
        print(f"    问题：{r['question']}")
        if r.get("options"):
            print(f"    {_options_label(r)}：{' / '.join(r['options'])}")
        print(f"    采用：{r['chosen']}" + (f"（{r['why']}）" if r.get("why") else ""))
        if r.get("kind") == "spec":
            print(f"    来源：spec {r.get('spec', '')}「{r.get('section', '')}」"
                  + (f" {r['spec_ref']}" if str(r.get("spec_ref", "")).startswith("C-") else ""))
        if r.get("merged_into"):
            print(f"    并入：{r['merged_into']}（同一件事，确认 / 推翻时一起看）")
        if r.get("commit"):
            print(f"    提交：{r['commit'][:12]}")
        if r.get("answer"):
            print(f"    改判：{r['answer']}")
    return 0


def cmd_confirm(ctx, a):
    with _decisions_txn(ctx) as d:
        pend = [r for r in d["items"] if r.get("status") == "pending"]
        if a.all:
            hit = [r for r in pend if not a.key or r["key"] == a.key]
        else:
            want = set(a.ids or [])
            if not want:
                die("confirm 需要决定编号（D3 D4）或 --all")
            known = {r["id"]: r for r in d["items"]}
            missing = sorted(want - set(known))
            if missing:
                die(f"没有这些决定：{', '.join(missing)}")
            hit = [known[i] for i in sorted(want) if known[i].get("status") == "pending"]
        for r in hit:
            r["status"] = "confirmed"
            r["resolved_at"] = now_iso()
    print("STATUS=ok")
    print(f"CONFIRMED={','.join(r['id'] for r in hit)}")
    return 0


def cmd_override(ctx, a):
    """The user disagrees with decision <ID>. Dispatcher decisions and merged lanes
    are only marked (the fix is a new change); a lane that is not merged yet is
    reset to the commit before the decision and re-run with the new answer."""
    recs = {r["id"]: r for r in load_decisions(ctx)["items"]}
    d = recs.get(a.id)
    if not d:
        die(f"没有决定 {a.id}")
    if d.get("status") not in ("pending", "confirmed"):
        die(f"{a.id} 已经是 {d.get('status')}")
    answer = (a.answer or "").strip()
    if not answer:
        die("override 需要 --answer \"<新决定>\"")
    mark = dict(status="overridden", answer=answer, resolved_at=now_iso())
    key = d["key"]
    lane = ctx.lane(key) if key != "-" else None
    if key == "-" or d.get("kind") == "dispatcher":
        _update_decisions(ctx, {a.id}, **mark)
        print("STATUS=ok")
        print("NEXT=dispatcher")
        print("REASON=这是调度者自己做的决定，没有对应的 lane 提交；调度者下一轮读 decisions 按新决定处理")
        return 0
    if d.get("kind") in ("audit", "spec"):
        # nothing to reset to: the worker made this choice (or skipped the suffix)
        # without stopping, the code that follows from it is already in the lane
        _update_decisions(ctx, {a.id}, needs_followup=True, **mark)
        print("STATUS=ok")
        print("NEXT=manual")
        if d.get("kind") == "spec":
            print(f"REASON={a.id} 是 worker 自己定下、写在 spec 里的取舍，没有可回退的提交；"
                  "按新决定开一条修正 chore 或 story（这一路还没合入时也可以 abandon 后让它重跑）")
        else:
            print(f"REASON={a.id} 记的是 {d.get('stage', '')} 派发时漏了 harness 后缀；要补跑就在这一路合入后"
                  "按 spec 手工复核，或开一条复审 chore")
        if d.get("spec"):
            print(f"SPEC={d['spec']}")
        return 0
    if not lane or lane.get("phase") in ("merged", "done", "abandoned"):
        _update_decisions(ctx, {a.id}, needs_followup=True, **mark)
        print("STATUS=ok")
        print("NEXT=manual")
        print(f"REASON={key} 已经合入 sprint 分支（或这一路已不在），不能再回退这一路；"
              "按新决定开一条修正 story，或者手工改")
        if d.get("commit"):
            print(f"DECISION_COMMIT={d['commit']}")
        return 0
    stage, _ = lane_stage(ctx, lane)
    if stage in ("working", "preparing", "integrating") or op_live(lane.get("op")):
        print("STATUS=busy")
        print(f"REASON={key} 正在{stage}，等这一路停下（看板上变成待合流、受阻或失败）再 override")
        return EXIT_BUSY
    if lane.get("phase") == "conflict" or _rebase_in_progress(Path(lane["worktree"])):
        die(f"{key} 处在合流冲突中，先解决冲突或 abandon 再 override")
    if lane.get("rebased"):
        # integrate rebased the lane and moved its tags onto the rewritten commits:
        # the recorded base is no longer on this branch's history
        die(f"{key} 已经在合流时 rebase 过，{a.id} 记录的回退点不在现在的分支上；"
            f"按看板「接手」一行处理，或 abandon 后让这条 story 重跑")
    wt = Path(lane["worktree"])
    base = d.get("base")
    if not base or git(["cat-file", "-e", f"{base}^{{commit}}"], cwd=wt).returncode != 0:
        die(f"{a.id} 没有记录可回退的提交（base），只能手工处理")
    if not _is_ancestor(ctx, base, git(["rev-parse", "HEAD"], cwd=wt).stdout.strip()):
        die(f"{a.id} 的回退点 {base[:12]} 不在 {key} 现在的分支上，只能手工处理")
    spec_at_base = None
    if not d.get("no_spec"):
        spec_at_base = d.get("spec") or _lane_spec(ctx, key, wt)
        if not spec_at_base or git(["cat-file", "-e", f"{base}:{spec_at_base}"], cwd=wt).returncode != 0:
            die(f"{a.id} 的回退点上没有 spec（{spec_at_base or '?'}），回退后没法写答复，只能手工处理")
    ahead = git(["rev-list", "--count", f"{base}..HEAD"], cwd=wt).stdout.strip() or "?"
    tags = harness_tags(ctx).get(key, set())
    drop, repoint = [], []
    for t in ("built", "followup-start", "followup"):
        if t in tags:
            sha = git(["rev-parse", f"refs/tags/harness/{key}/{t}^{{commit}}"], cwd=ctx.root).stdout.strip()
            if not _is_ancestor(ctx, sha, base):
                # a B3 decision (built survives the reset): followup-start still means
                # "B3 has started", keep it at the reset point. A B1 decision drops it.
                b3 = t == "followup-start" and "built" in tags and "built" not in drop
                (repoint if b3 else drop).append(t)
    # decisions made after this one were answered on commits the reset throws away
    later = [r for r in recs.values() if r["key"] == key and r["id"] != a.id
             and r.get("status") in ("pending", "confirmed", "overridden")
             and r.get("base") and r["base"] != base and _is_ancestor(ctx, base, r["base"])]
    # decisions from the same reopen batch survive the reset with their current answer
    same = [r for r in recs.values() if r["key"] == key and r["id"] != a.id and r.get("base") == base
            and r.get("status") in ("pending", "confirmed", "overridden")]
    if not a.yes:
        print("STATUS=confirm")
        print(f"REASON=override 会把 {key} 的 worktree 恢复到 {a.id} 之前的提交 {base[:12]}，"
              f"丢掉之后的 {ahead} 个提交，再按新决定重跑这一路；确认后加 --yes")
        for t in drop:
            print(f"DROP_TAG=harness/{key}/{t}")
        for t in repoint:
            print(f"MOVE_TAG=harness/{key}/{t} → {base[:12]}")
        for r in later:
            print(f"SUPERSEDE={r['id']}（在 {a.id} 之后做的决定，回退后作废）")
        dirty = _wt_dirty(wt)
        for ln in dirty[:20]:
            print(f"DISCARD={ln}")
        return 1
    r1 = git(["reset", "-q", "--hard", base], cwd=wt)
    r2 = git(["clean", "-fdq"], cwd=wt)
    if r1.returncode != 0 or r2.returncode != 0:
        die(f"恢复 worktree 失败：{(r1.stderr + r2.stderr).strip()}", f"WORKTREE={wt}")
    for t in drop:
        git(["tag", "-d", f"harness/{key}/{t}"], cwd=ctx.root)
    for t in repoint:
        git(["tag", "-f", f"harness/{key}/{t}", base], cwd=ctx.root)

    def _label(r):
        return {"confirmed": "已确认", "overridden": "用户改判"}.get(r.get("status"), "按推荐项代答，待确认")

    entries = [{"id": r["id"], "question": r["question"], "answer": r.get("answer") or r["chosen"],
                "tag": f"{r['id']}，{_label(r)}"} for r in same]
    entries.append({"id": a.id, "question": d["question"], "answer": answer, "tag": f"{a.id}，用户改判"})
    if d.get("no_spec"):
        # no spec to write into: the answers live in notes.json and reach the next
        # worker prompt; the reset already removed whatever that build produced
        notes = read_json(_notes_path(ctx, key)) or {"entries": []}
        gone = {r["id"] for r in later} | {e["id"] for e in entries}
        notes["entries"] = [e for e in notes.get("entries", []) if e.get("id") not in gone] + entries
        write_json(_notes_path(ctx, key), notes)
        info = {"base": base, "head": base, "spec": None, "appendix": _clarifications_text(notes["entries"])}
    else:
        info = _reopen(ctx, lane, title=f"Clarifications（{_today()}，用户改判 {a.id}）", entries=entries,
                       status=d.get("reopen_status"), subject=f"docs({key}): 按用户改判 {a.id} 更新答复")
    _update_decisions(ctx, {a.id}, base=info["base"], commit=info["head"], **mark)
    if later:
        _update_decisions(ctx, {r["id"] for r in later}, status="superseded", resolved_at=now_iso())
    if same:
        _update_decisions(ctx, {r["id"] for r in same}, base=info["base"], commit=info["head"])
    lane["phase"] = "prepared"
    lane.pop("hold_reason", None)
    lane.pop("hold_kind", None)
    lane.setdefault("notes", []).append(f"override {a.id}: {answer[:200]}")
    ctx.save_lane(lane)
    print(f"RESET={base}")
    for t in drop:
        print(f"DELETED_TAG=harness/{key}/{t}")
    for r in later:
        print(f"SUPERSEDED={r['id']}")
    _print_reopened(info)
    return 0


# ------------------------------------------------------------------ environment
#
# A story that needs a running service (database, integration env) used to have
# its worker halt on the first verification. `env_check_command` says whether the
# environment is up; `env_up_command` brings it up. launch runs them before it
# starts a worker, integrate before verify_command. Every self-heal is printed as
# a SELF_HEAL= line and noted on the lane.

def _env_run(ctx, cmd: str, lane, timeout: int):
    env = dict(os.environ, SUPERH_MAIN_ROOT=str(ctx.root))
    if lane:
        env.update(SUPERH_KEY=lane["key"], SUPERH_WORKTREE=str(lane.get("worktree", "")))
    return run_group(["sh", "-c", cmd], cwd=ctx.root, env=env, timeout=timeout,
                     on_start=_record_child(ctx, lane) if lane else None)


def _ensure_env(ctx, lane) -> dict:
    """{"ok": bool, "detail": str, "output": str, "healed": bool}."""
    check = str(ctx.config.get("env_check_command") or "").strip()
    up = str(ctx.config.get("env_up_command") or "").strip()
    if not check and not up:
        return {"ok": True, "detail": "", "output": "", "healed": False}
    timeout = int(ctx.config.get("env_timeout_sec") or 600)

    def ok_of(r):
        return not r["timed_out"] and r["rc"] == 0

    with _guard(ctx, ".env.guard"):
        if check:
            r = _env_run(ctx, check, lane, min(timeout, 300))
            if ok_of(r):
                return {"ok": True, "detail": "", "output": "", "healed": False}
            if not up:
                return {"ok": False, "detail": f"env_check_command 不通过（{'超时' if r['timed_out'] else 'exit=' + str(r['rc'])}），"
                        "没有配 env_up_command", "output": (r["out"] + r["err"])[-3000:], "healed": False}
        r = _env_run(ctx, up, lane, timeout)
        if not ok_of(r):
            return {"ok": False, "detail": f"env_up_command 失败（{'超时 ' + str(timeout) + 's' if r['timed_out'] else 'exit=' + str(r['rc'])}）",
                    "output": (r["out"] + r["err"])[-3000:], "healed": False}
        if check:
            r = _env_run(ctx, check, lane, min(timeout, 300))
            if not ok_of(r):
                return {"ok": False, "detail": "env_up_command 跑完了，env_check_command 仍不通过",
                        "output": (r["out"] + r["err"])[-3000:], "healed": False}
    if check:
        return {"ok": True, "detail": "env_check_command 不通过，已执行 env_up_command 起好", "output": "", "healed": True}
    return {"ok": True, "detail": "", "output": "", "healed": False}


def _settings_model() -> str:
    if os.environ.get("ANTHROPIC_MODEL"):
        return os.environ["ANTHROPIC_MODEL"] + "（ANTHROPIC_MODEL）"
    d = read_json(Path.home() / ".claude" / "settings.json") or {}
    return str(d.get("model") or "")


# ------------------------------------------------------------- lifecycle helpers

def _artifact_rel(ctx, name: str) -> str:
    return f"{ctx.artifacts_rel().rstrip('/')}/{name}"


def _story_status_at(ctx, rev: str, key: str):
    """Status of `key` in sprint-status.yaml as of commit `rev` (None: unreadable)."""
    if _bmad().is_v7(ctx.root):
        return _bmad().status_at(ctx.root, rev, key)
    blob = _blob_at(ctx, rev, f"{ctx.artifacts_rel().rstrip('/')}/sprint-status.yaml")
    if not blob:
        return None
    with tempfile.TemporaryDirectory() as td:
        p = Path(td) / "sprint-status.yaml"
        p.write_bytes(blob)
        import io
        from contextlib import redirect_stdout
        try:
            with redirect_stdout(io.StringIO()):   # parse_sprint's die() prints STATUS=halt
                stories, _ = parse_sprint(p)
        except SystemExit:
            return None
    return next((st["status"] for st in stories if st["key"] == key), None)


def codex_skipped(ctx, rows=None) -> dict:
    """issue #44: unresolved <KEY>.codex-skipped.json in the main worktree, and the
    epics where two stories next to each other (sprint-status order, counting only
    done or skipped ones) were both skipped. rows = analyze() rows when at hand."""
    d = ctx.root / ctx.artifacts_rel()
    items = []
    for f in sorted(d.glob("*.codex-skipped.json")) if d.is_dir() else []:
        key = f.name[:-len(".codex-skipped.json")]
        data = read_json(f)
        data = data if isinstance(data, dict) else {}
        items.append({"key": key, "epic": epic_of(key), "reason": str(data.get("reason") or "?"),
                      "skipped_at": str(data.get("skipped_at") or "")})
    skipped = {i["key"] for i in items}
    consecutive = []
    if rows and skipped:
        by_epic = {}
        for r in rows:
            if r["key"] in skipped or r.get("status") == "done":
                by_epic.setdefault(r["epic"], []).append(r["key"])
        for e, keys in by_epic.items():
            pairs = [[a, b] for a, b in zip(keys, keys[1:]) if a in skipped and b in skipped]
            if pairs:
                consecutive.append({"epic": e, "pairs": pairs})
    return {"items": items, "consecutive": consecutive}


def codex_story_gate(ctx, skipped: dict, keys: list) -> dict | None:
    """issue #63: a release story must not be built on stories whose codex review was
    skipped and never caught up. `codex_gate_stories` (globs) names those stories; with
    codex_skip_gate: block they are not launched while their epic still has markers."""
    try:
        hc, _ = ctx.harness()
        globs = hc.get_codex_gate_stories()
        mode = str(hc._cli_get("codex_skip_gate", "warn")[0] or "warn").strip().strip("'\"").lower()
    except (AttributeError, ImportError):
        return None
    epics = {i["epic"] for i in skipped["items"]}
    hit = [k for k in keys if epic_of(k) in epics and any(fnmatch.fnmatchcase(k, g) for g in globs)]
    if not hit:
        return None
    return {"mode": "block" if mode == "block" else "warn", "stories": hit, "epics": sorted({epic_of(k) for k in hit}),
            "missing": [i["key"] for i in skipped["items"] if i["epic"] in {epic_of(k) for k in hit}]}


def cmd_postmerge(ctx, a):
    """Read-only: which close-out step (run.md §4) a merged lane still needs.
    Every answer is derived from facts on disk, so an interrupted close-out
    resumes at the first unfinished step instead of redoing finished ones."""
    key = a.key
    lane = ctx.lane(key)
    if not lane:
        die(f"lane {key} 不存在")
    if lane.get("phase") not in ("merged", "done"):
        die(f"lane {key} phase={lane.get('phase')}，还没合入 sprint 分支")
    res = read_json(ctx.lane_path(key, "result")) or {}
    reason = res.get("codex_skip_reason") or ""
    marker = ctx.root / _artifact_rel(ctx, f"{key}.codex-skipped.json")
    resolved = ctx.root / _artifact_rel(ctx, f"{key}.codex-skipped.resolved.json")
    if not reason:
        marker_state = "none"
    elif marker.exists() or resolved.exists():
        marker_state = "present"
    else:
        marker_state = "write"
    done_sha = git(["rev-parse", "--verify", "--quiet", f"refs/tags/harness/{key}/done^{{commit}}"],
                   cwd=ctx.root).stdout.strip()
    if done_sha and not _is_ancestor(ctx, done_sha, "HEAD"):
        die(f"harness/{key}/done 指向的提交不在 sprint 分支上（{done_sha[:12]}），需要人工核对")
    hs = subprocess.run(["python3", ".claude/harness/scripts/harness-state.py", key, "--json"],
                        cwd=ctx.root, capture_output=True, text=True)
    try:
        hsj = json.loads(hs.stdout)
        code = hsj.get("next_action_code")
    except ValueError:
        hsj, code = {}, None
    # issue #44: since 0.5.6 a codex layer skipped inside bmad-build-auto makes B3
    # mandatory and `report ready` refuses a lane without the followup tag. A lane
    # merged by an older worker never ran it; B3 can't run on the sprint branch, so
    # close it out and say so instead of halting.
    legacy_no_followup = code == "followup" and bool(hsj.get("codex_layer_skipped"))
    early = bool(done_sha) and _story_status_at(ctx, done_sha, key) not in (None, "done")
    if early:
        # issue #45: the tag went on before the sync commit (it was interrupted, or
        # came later): the story is not closed out on the tagged commit. build-sync
        # --commit --tag syncs what is missing and moves the tag onto the sync.
        nxt = "sync"
    elif done_sha:
        nxt = "finish"
    elif code == "tag-only":
        nxt = "tag"
    elif code == "sync" or (code == "codex" and marker_state == "write") or legacy_no_followup:
        # `codex` before the marker exists is expected: the worker skipped B2 and
        # the marker is written by the dispatcher (HZ B4 step 0), which re-routes to sync.
        nxt = "sync"
    else:
        nxt = "halt"
    # issue #40: a submodule checkout left behind the gitlink makes the main
    # worktree dirty; build-sync and the next integrate both need it clean. It
    # comes first even over halt: harness-state reads that dirt as blocked-dirty.
    stale = _stale_submodules(ctx)
    if stale:
        nxt = "submodule-update"
    print(f"NEXT={nxt}")
    if stale:
        for p, c, g in stale:
            print(f"SUBMODULE_STALE={p} {(c or 'none')[:12]} {g[:12]}")
        print("REASON=主 worktree 里子模块的检出和 sprint 分支上的指针对不上（git status 显示 M <子模块路径>），"
              "build-sync 和下一次合流都要求主 worktree 干净")
        print(f"FIX={SH_CMD} submodule-update")
    print(f"MARKER={marker_state}")
    print(f"CODEX_SKIP_REASON={reason}")
    print(f"DONE_TAG={done_sha or 'none'}")
    print(f"HARNESS_STATE={code}")
    print(f"FOLLOWUP_NOTE={res.get('followup_note', '')}")
    if res.get("unchecked_note"):
        print(f"BUILD_SYNC_ARGS=--accept-unchecked {shlex.quote(res['unchecked_note'])}")
    if early:
        print(f"WARN=done tag 打早了：harness/{key}/done 指向 {done_sha[:12]}，那个提交里 sprint-status 的 {key} "
              f"还是 {_story_status_at(ctx, done_sha, key)}，sync 没有落在 tag 里。重跑 build-sync --commit --tag，"
              "它会补上 sync 并把 tag 挪到 sync 提交上")
    if legacy_no_followup:
        print(f"WARN={key} 的 codex 层在 bmad-build-auto 里被跳过，合入时没有做 follow-up review"
              "（0.5.6 之前的 worker 不要求）。照常收口；codex 恢复后用 /super-harness:codex-catchup 补跑")
    if nxt == "halt":
        print(f"REASON=harness-state 给出 {code!r}，不是收口阶段该有的状态，需要人工核对")
        print(f"HARNESS_STATE_RAW={(hs.stdout or hs.stderr).strip()[:600]}")
    return 0


def cmd_mark(ctx, a):
    lane = ctx.lane(a.key)
    if not lane:
        die(f"lane {a.key} 不存在")
    if not a.phase:
        die("mark 需要 --phase")
    if a.phase == "done":
        if "done" not in harness_tags(ctx).get(a.key, set()):
            die(f"harness/{a.key}/done tag 不存在，不能标 done")
    lane["phase"] = a.phase
    if a.phase == "held":
        lane["hold_reason"] = a.reason or "调度者挂起"
        lane.pop("hold_kind", None)
    if a.reason:
        lane.setdefault("notes", []).append(f"{a.phase}: {a.reason}")
    ctx.save_lane(lane)
    print("STATUS=ok")
    if a.phase == "done":
        _release_resources(ctx)
    return 0


# ------------------------------------------------------------------ retro gate
#
# issue #39: with retro_gate: block the pre-commit hook refuses a commit that adds a
# story spec while category: dev retro items are unfulfilled. bmad-build-auto only
# commits in Finalize, so a lane launched while items are open runs B1 to the end
# and is stopped there. tick checks before every launch (not only when an epic
# starts) and asks for pipeline.md §0.A.0 first; `regate` brings a lane cut before
# the fulfilment (or one already stopped in Finalize) onto the sprint branch.

def retro_gate_mode(ctx) -> str:
    try:
        hc, _ = ctx.harness()
        return str(hc._cli_get("retro_gate", "warn")[0] or "warn").strip().strip("'\"").lower()
    except SystemExit:
        raise
    except Exception:
        return "warn"


def pending_dev_retro(ctx, sprint_file=None) -> dict:
    """grep_pending_dev_retro_items.sh on a sprint-status.yaml (default: the main
    worktree's). pending is None when the script could not tell."""
    script = ctx.harness_scripts / "grep_pending_dev_retro_items.sh"
    path = Path(sprint_file or ctx.sprint_file())
    out = {"pending": 0, "with_spec": 0, "no_spec": 0, "items": []}
    if not script.exists() or not path.exists():
        return out
    r = subprocess.run(["bash", str(script), str(path)], cwd=ctx.root, capture_output=True, text=True)
    if r.returncode != 0:
        return dict(out, pending=None, error=(r.stderr or r.stdout).strip()[:300])
    names = {"_PENDING_DEV_": "pending", "_WITH_SPEC_": "with_spec", "_NO_SPEC_": "no_spec"}
    for ln in r.stdout.splitlines():
        if ln.startswith("ITEM\t"):
            f = ln.split("\t")
            out["items"].append(f"{f[1]}.{f[2]}" if len(f) > 2 else ln)
            continue
        k, _, v = ln.partition(":")
        if k in names and v.strip().isdigit():
            out[names[k]] = int(v.strip())
    return out


def _gate_blocked(ctx, key) -> bool:
    """The worker reported blocked because the retro gate refused its Finalize commit
    (pipeline.md §3.3 (c): the halt text names retro_gate)."""
    res = read_json(ctx.lane_path(key, "result")) or {}
    return res.get("status") == "blocked" and "retro_gate" in f"{res.get('halt', '')}\n{res.get('summary', '')}"


def _spec_committed(ctx, lane) -> bool:
    wt = Path(lane.get("worktree", ""))
    if not wt.is_dir():
        return False
    spec = _lane_spec(ctx, lane["key"], wt)
    return bool(spec) and git(["cat-file", "-e", f"HEAD:{spec}"], cwd=wt).returncode == 0


def retro_gate_plan(ctx, lanes, stages, new_keys, queued) -> dict | None:
    """None unless retro_gate is block and something is about to start (or is stopped
    by the gate). held: wait for §0.A.0 in the main worktree; regate: the main
    worktree is clear but the lane still carries the old sprint-status."""
    if retro_gate_mode(ctx) != "block":
        return None
    blocked = sorted(k for k, (s, _) in stages.items() if s == "blocked" and _gate_blocked(ctx, k))
    # a lane whose spec is committed is past the gate: the hook only checks new specs
    waiting = [k for k in queued if not _spec_committed(ctx, lanes[k])]
    if not (new_keys or waiting or blocked):
        return None
    main = pending_dev_retro(ctx)
    held, regate = [], []
    if main["pending"]:
        held = list(new_keys)
    for k in waiting:
        lp = pending_dev_retro(ctx, Path(lanes[k]["worktree"]) / ctx.artifacts_rel() / ctx.sprint_file().name)
        if lp["pending"]:
            (held if main["pending"] else regate).append(k)
    for k in blocked:
        (held if main["pending"] else regate).append(k)
    # a regate that stopped on a conflict is the person's until they resolve it (or
    # the sprint branch moves): offering it again would loop tick → regate → halt
    head = git(["rev-parse", "--verify", "--quiet", f"{ctx.sprint_branch()}^{{commit}}"], cwd=ctx.root).stdout.strip()
    stuck = [k for k in regate if _regate_stuck(lanes[k], head)]
    regate = [k for k in regate if k not in stuck]
    return {"mode": "block", "pending": main["pending"], "with_spec": main["with_spec"], "no_spec": main["no_spec"],
            "items": main["items"][:20], "error": main.get("error"), "held": held, "regate": regate,
            "regate_stuck": stuck, "blocked": blocked}


def _regate_stuck(lane, sprint_head: str) -> bool:
    wt = Path(lane.get("worktree", ""))
    if wt.is_dir() and _conflicted(wt):
        return True
    f = lane.get("regate_failed") or {}
    return bool(f) and f.get("onto") == sprint_head


_BASELINE_RE = re.compile(r"(?m)^(baseline_revision:[ \t]*)(['\"]?)([0-9a-fA-F]{7,40})\2")


def _move_baseline(path: Path, old: str, new: str) -> str:
    """Point spec frontmatter baseline_revision from `old` to `new`; returns what was done."""
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return "no-spec"
    m = re.match(r"^---\r?\n(.*?\r?\n)---\r?\n", text, re.S)
    mm = _BASELINE_RE.search(m.group(1)) if m else None
    if not mm:
        return "absent"
    cur = mm.group(3).lower()
    if cur == new or new.startswith(cur):
        return f"unchanged {cur}"
    if not old or not old.startswith(cur):
        return f"kept {cur}（不是这一路原来的起点 {old[:12]}）"
    fm = m.group(1)
    fm = fm[:mm.start()] + f"{mm.group(1)}{mm.group(2)}{new}{mm.group(2)}" + fm[mm.end():]
    write_atomic(path, text[:m.start(1)] + fm + text[m.end(1):])
    return f"{cur} → {new}"


def cmd_regate(ctx, a):
    """Bring a lane onto the current sprint branch after the retro gate was fulfilled
    in the main worktree (pipeline.md §0.A.0): set aside what is not committed, rebase
    the lane branch onto the sprint branch (the fulfilment commits are there), put the
    changes back, move harness/<KEY>/start and the spec's baseline_revision. A lane the
    gate stopped in Finalize is requeued; the worker commits what Finalize could not."""
    key = a.key
    lane = ctx.lane(key)
    if not lane:
        die(f"lane {key} 不存在")
    stage, _ = lane_stage(ctx, lane)
    if lane.get("phase") in ("done", "abandoned", "merged", "integrating", "conflict", "held") \
            or stage not in ("queued", "blocked", "failed", "crashed"):
        die(f"lane {key} 阶段 {stage}（phase={lane.get('phase')}），regate 只用于还没启动、或被 retro_gate 拦下的 lane")
    tags = harness_tags(ctx).get(key, set())
    if "built" in tags:
        die(f"lane {key} 已经过了 B1（有 harness/{key}/built），retro_gate 只拦新 spec 的提交，用不着 regate")
    wt = Path(lane["worktree"])
    if not wt.is_dir():
        die(f"worktree {wt} 不存在")
    if _rebase_in_progress(wt):
        die("lane worktree 正处在 rebase 中，先处理完", f"WORKTREE={wt}")
    left = _conflicted(wt)
    if left:
        die("lane worktree 里还有没解决的冲突：编辑这些文件去掉冲突标记、git add，再执行一次 regate",
            *[f"CONFLICT_FILE={p}" for p in left], f"WORKTREE={wt}")
    if retro_gate_mode(ctx) == "block":
        mp = pending_dev_retro(ctx)
        if mp["pending"]:
            die(f"主 worktree 还有 {mp['pending']} 条 dev retro 项没兑现，先按 pipeline.md §0.A.0 兑现再 regate",
                *[f"ITEM={i}" for i in mp["items"][:20]])
    sb = ctx.sprint_branch()
    onto = git(["rev-parse", "--verify", "--quiet", f"{sb}^{{commit}}"], cwd=ctx.root).stdout.strip()
    if not onto:
        die(f"找不到 sprint 分支 {sb}")
    head = git(["rev-parse", "HEAD"], cwd=wt).stdout.strip()
    start = git(["rev-parse", "--verify", "--quiet", f"refs/tags/harness/{key}/start^{{commit}}"],
                cwd=ctx.root).stdout.strip()
    old_base = start or lane.get("base") or ""
    saved_ref = f"refs/superh/regate/{key}"
    rebased = False
    if git(["merge-base", "--is-ancestor", onto, head], cwd=wt).returncode != 0:
        # set aside: tracked changes (index and worktree) as a stash-like commit kept
        # under our own ref (not refs/stash, which every worktree shares), untracked
        # files moved out of the tree
        saved = git(["stash", "create", f"superh regate {key}"], cwd=wt).stdout.strip()
        if saved:
            git(["update-ref", saved_ref, saved], cwd=wt, check=True)
        untracked = [p for p in git(["ls-files", "--others", "--exclude-standard", "-z"], cwd=wt).stdout.split("\0")
                     if p]
        hold = ctx.state / "regate" / key
        for p in untracked:
            dst = hold / p
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(wt / p), str(dst))

        def put_back(where: str):
            """Restore what was set aside; returns the conflicted files."""
            conflicts = []
            if saved:
                r = git(["stash", "apply", "--index", saved], cwd=wt)
                if r.returncode != 0 and not _conflicted(wt):
                    # the index could not be restored as it was: changes come back unstaged
                    git(["reset", "-q", "--hard", "HEAD"], cwd=wt)
                    r = git(["stash", "apply", saved], cwd=wt)
                conflicts = _conflicted(wt)
                if r.returncode != 0 and not conflicts:
                    die(f"{where}恢复没提交的改动失败：{(r.stderr or r.stdout).strip()[:300]}；改动保存在 {saved_ref}"
                        f"（{saved}），可以 cd {wt} && git stash apply {saved}", f"WORKTREE={wt}")
            kept = []
            for p in untracked:
                src, dst = hold / p, wt / p
                if dst.exists():
                    kept.append(str(src))
                    continue
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(src), str(dst))
            for k in kept:
                print(f"UNTRACKED_KEPT={k}（工作区里已经有同名文件，没有放回）")
            return conflicts

        if saved:
            git(["reset", "-q", "--hard", "HEAD"], cwd=wt)
        r = git(["-c", "core.hooksPath=/dev/null", "rebase", "-q", onto], cwd=wt, env=_git_env())
        if r.returncode != 0:
            files = _conflicted(wt)
            git(["rebase", "--abort"], cwd=wt)
            put_back("rebase 失败后")
            lane["regate_failed"] = {"onto": onto, "files": files[:20], "at": now_iso(), "step": "rebase"}
            ctx.save_lane(lane)
            die(f"lane 分支 rebase 到 {sb}（{onto[:12]}）时冲突，已经退回原样、没提交的改动也放回了。"
                "这一路自己的提交和兑现 retro 项的提交改了同一处，需要人处理",
                *[f"CONFLICT_FILE={p}" for p in files], f"STDERR={(r.stderr or r.stdout).strip()[:300]}",
                f"WORKTREE={wt}")
        rebased = True
        conflicts = put_back("rebase 之后")
        if conflicts:
            lane.setdefault("notes", []).append(f"regate: 恢复改动时冲突 {', '.join(conflicts[:6])}")
            lane["regate_failed"] = {"onto": onto, "files": conflicts[:20], "at": now_iso(), "step": "apply"}
            ctx.save_lane(lane)
            die("lane 已经 rebase 到 sprint 分支，放回没提交的改动时冲突（兑现 retro 项的提交改了同样的文件）。"
                "编辑这些文件去掉冲突标记、git add，再执行一次 regate 完成剩下的步骤",
                *[f"CONFLICT_FILE={p}" for p in conflicts], f"SAVED={saved_ref} {saved}", f"WORKTREE={wt}")
        if hold.is_dir() and not any(f for _d, _s, fs in os.walk(hold) for f in fs):
            shutil.rmtree(hold, ignore_errors=True)
    new_head = git(["rev-parse", "HEAD"], cwd=wt).stdout.strip()
    print(f"REGATE_FROM={old_base or '?'}")
    print(f"REGATE_ONTO={onto}")
    print(f"REBASED={'yes' if rebased else 'no（lane 已经在 sprint 分支最新提交之上）'}")
    if start and start != onto and _is_ancestor(ctx, start, onto) and _is_ancestor(ctx, onto, new_head):
        git(["tag", "-f", f"harness/{key}/start", onto], cwd=ctx.root, check=True)
        print(f"START_TAG_MOVED=harness/{key}/start {start} → {onto}")
    spec = _lane_spec(ctx, key, wt)
    if spec:
        print(f"BASELINE_REVISION={_move_baseline(wt / spec, old_base, onto)}")
    if git(["rev-parse", "--verify", "--quiet", saved_ref], cwd=wt).returncode == 0:
        git(["update-ref", "-d", saved_ref], cwd=wt)   # left by a run that stopped on a conflict, now resolved
    dirty = _wt_dirty(wt)
    lane.pop("regate_failed", None)
    lane["base"] = onto
    lane["regated"] = {"at": now_iso(), "from": old_base, "onto": onto, "dirty": len(dirty),
                       "for_attempt": int(lane.get("attempts") or 0) + 1, "gate": _gate_blocked(ctx, key)}
    lane.setdefault("notes", []).append(f"regate onto {onto[:12]}")
    ctx.save_lane(lane)
    print(f"DIRTY_FILES={len(dirty)}")
    if stage == "queued":
        print("STATUS=ok")
        return 0
    print("REQUEUE=yes（下一次 worker 从 Finalize 的提交接着做）")
    return _retry_one(ctx, key, False)


def cmd_retry(ctx, a):
    if a.rate_limited:
        # issue #45: the rate-limited lanes tick offers now (rate_retry), not all of them
        if a.key:
            die("retry --rate-limited 不带 KEY")
        lanes = ctx.all_lanes()
        stages = {k: lane_stage(ctx, l) for k, l in lanes.items()}
        plan = rate_plan(ctx, lanes, stages)
        if not plan["retry"]:
            print("STATUS=skip")
            print("REASON=没有到点可以续跑的限流 lane" + (f"（最早 {_local_time(plan['next_at'])}）" if plan["next_at"] else ""))
            return 0
        rc = 0
        for k in plan["retry"]:
            print(f"LANE={k}")
            if k in plan["probe"]:
                print(f"RATE_PROBE={k}（账号用量上限：先只续跑这一路，跑满 {RATE_PROBE_SEC // 60} 分钟没再撞上限再放开其余的）")
            try:
                r = _retry_one(ctx, k, a.reset)
            except SystemExit as e:
                r = e.code if isinstance(e.code, int) else 1
            rc = rc or r
        return rc
    if a.disk_full:
        # board's batch command for every lane that died on a full disk (issue #31)
        if a.key:
            die("retry --disk-full 不带 KEY")
        keys = sorted(k for k, l in ctx.all_lanes().items()
                      if l.get("phase") not in ("done", "abandoned") and lane_stage(ctx, l)[0] == "disk_full")
        if not keys:
            print("STATUS=skip")
            print("REASON=没有磁盘写满的 lane")
            return 0
        gate = _disk_gate(ctx, "先腾出空间再重排")
        if gate is not None:
            return gate
        rc = 0
        for k in keys:
            print(f"LANE={k}")
            try:
                r = _retry_one(ctx, k, a.reset)
            except SystemExit as e:  # die() for this lane: report it and go on with the rest
                r = e.code if isinstance(e.code, int) else 1
            rc = rc or r
        return rc
    if not a.key:
        die("retry 需要 KEY（或 --disk-full / --rate-limited）")
    return _retry_one(ctx, a.key, a.reset)


def _retry_one(ctx, key, reset: bool) -> int:
    lane = ctx.lane(key)
    if not lane:
        die(f"lane {key} 不存在")
    stage, _ = lane_stage(ctx, lane)
    if stage not in ("blocked", "failed", "quota", "crashed", "held", "disk_full", "reclaimed", "rate_limited") or \
            lane.get("phase") in ("merged", "conflict", "integrating"):
        die(f"lane {key} 阶段 {stage}（phase={lane.get('phase')}），不能 retry worker")
    if not Path(lane["worktree"]).is_dir():
        die("worktree 已不存在，无法续作；用 abandon 后重新 prepare")
    if lane.get("hold_kind") in ("prepare", "foreign") or str(lane.get("hold_reason", "")).startswith("prepare 失败"):
        die("这一路卡在 prepare 阶段，retry 不会重跑 prepare；修好原因后 abandon --yes 再重新 prepare")
    if lane.get("phase") != "held":
        # a spec cut short by a full disk would otherwise send the worker off on half a spec
        guard = _spec_guard(ctx, lane, restore=True)
        for ln in guard:
            print(ln)
        if guard or lane.get("spec_backup"):
            ctx.save_lane(lane)
        _retry_check_worktree(ctx, lane, reset)
    elif reset:
        die("held 的 lane 已经有 commit 等着合流，--reset 不适用；按看板「接手」一行处理")
    _print_orphans(Path(lane["worktree"]))
    lane["phase"] = "prepared"
    lane.pop("hold_reason", None)
    lane.pop("hold_kind", None)
    if stage == "disk_full":
        lane["disk_retries"] = int(lane.get("disk_retries") or 0) + 1
    if stage == "reclaimed":
        lane["mem_retries"] = int(lane.get("mem_retries") or 0) + 1
        lane["mem_retry_at"] = now_iso()
    if stage == "rate_limited":
        rl = _rate_limit_of(ctx, lane, read_json(ctx.lane_path(key, "proc"))) or {}
        lane["rate_retries"] = int(lane.get("rate_retries") or 0) + 1
        lane["rate_retry_at"] = now_iso()
        lane["rate_retry_kind"] = rl.get("kind") or "server"
        lane["rate_retry_pending"] = True
    pend = _keep_patch_pending(ctx, key, Path(lane["worktree"]))
    for p in pend:
        print(f"KEEP_PATCH={p}（工作树里没有这些改动，worker 续跑时会从它接着做）")
    lane.setdefault("notes", []).append(f"retry after {stage}")
    ctx.save_lane(lane)
    print("STATUS=ok")
    return 0


def _retry_check_worktree(ctx, lane, reset: bool):
    """A worker that died mid-build leaves uncommitted changes behind. When the lane
    has no commit since its start point and no spec for the story, nothing can pick
    those changes up again: B0 halts on the dirty tree, bmad-build-auto refuses to
    start. retry says so instead of queueing a worker that is bound to fail, and
    `--reset` throws the leftovers away (issue #16). With commits or a spec the
    worker continues from harness-state, so the tree is left as it is."""
    key, wt = lane["key"], Path(lane["worktree"])
    dirty = [ln for ln in git(["status", "--porcelain"], cwd=wt).stdout.splitlines() if ln.strip()]
    if not dirty:
        if reset:
            print("NOTE=worktree 是干净的，不需要 --reset")
        return
    start = git(["rev-parse", "--verify", "--quiet", f"refs/tags/harness/{key}/start^{{commit}}"],
                cwd=ctx.root).stdout.strip() or lane.get("base", "")
    ahead = git(["rev-list", "--count", f"{start}..HEAD"], cwd=wt).stdout.strip() if start else ""
    try:
        spec = _harness_spec_mod().find_story_md(key, wt, ctx.artifacts_rel())
    except (ImportError, AttributeError):
        spec = "?"
    if ahead != "0" or spec:
        why = f"已有 {ahead} 个 commit" if ahead != "0" else f"已有 spec {spec}"
        print(f"WARN=worktree 有未提交的改动，这一路{why}，worker 会按 harness-state 续作；"
              f"续作失败时 cd {wt} 手工处理")
        if reset:
            die(f"这一路{why}，--reset 只用于没有 commit、也没有 spec 的半成品，不会替你丢掉已有进度",
                f"WORKTREE={wt}")
        return
    if not reset:
        die("lane worktree 里有没提交的半成品（没有 commit，也没有 spec），worker 重跑时 B0 和 bmad-build-auto "
            f"都会因为工作区不干净而停下。确认不要这些改动后执行 {SH_CMD} retry {key} --reset，"
            f"会恢复到 {start[:12]} 并删掉未跟踪文件（被 .gitignore 忽略的不动）",
            *[f"DIRTY={d}" for d in dirty[:30]], f"WORKTREE={wt}")
    r1 = git(["reset", "--hard", start], cwd=wt)
    r2 = git(["clean", "-fd"], cwd=wt)
    if r1.returncode != 0 or r2.returncode != 0:
        die(f"恢复 worktree 失败：{(r1.stderr + r2.stderr).strip()}", f"WORKTREE={wt}")
    for d in dirty[:30]:
        print(f"DISCARDED={d}")
    print(f"RESET={start}")


def _close_codex_broker(ctx, wt: Path):
    """issue #54: a codex app-server broker registered for this worktree is stopped by
    nobody once the directory is gone."""
    script = ctx.harness_scripts / "run_codex_review.sh"
    if not script.is_file():
        return
    try:
        r = subprocess.run(["bash", str(script), "--close-broker", "--cwd", str(wt)], cwd=ctx.root, capture_output=True,
                           text=True, errors="replace", timeout=60)
    except (OSError, subprocess.SubprocessError):
        return
    for ln in r.stdout.splitlines():
        if (ln.startswith("BROKER_CLOSED=") and not ln.endswith("=none")) or ln.startswith("WARN="):
            print(ln)


# issue #57: a sub-agent whose completion notice was lost left a background command
# running; after the story was closed out it brought a throw-away compose project up
# again. Commands started through `superh.py bg` are recorded, so the close-out can
# name and stop them; containers are matched by the project's own naming rule.

def _bg_path(ctx, key: str) -> Path:
    return ctx.state / "bg" / f"{key}.json"


def bg_live(ctx, key: str) -> list:
    d = read_json(_bg_path(ctx, key))
    return [r for r in (d or {}).get("items") or [] if _group_alive(r)]


def _group_alive(r) -> bool:
    """The command's process group still has a member (its leader may have exited)."""
    pid = int(r.get("pid") or 0)
    if not pid:
        return False
    if proc_matches(pid, r.get("pid_start")):
        # killed but not reaped yet (its parent is init / launchd) is not running
        try:
            st = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True, timeout=10).stdout
        except (OSError, subprocess.SubprocessError):
            st = ""
        return not st.strip().startswith("Z")
    if pid_alive(pid):       # the pid now belongs to somebody else
        return False
    try:
        os.killpg(pid, 0)
        return True
    except OSError:
        return False


def cmd_bg(ctx, a):
    """bg <KEY> -- <command>: start it in its own session, output to a file, recorded."""
    argv = list(a.command or [])
    argv = argv[1:] if argv[:1] == ["--"] else argv
    if not argv:
        die("bg 需要命令：superh.py bg <story key> -- <命令>")
    shell = len(argv) == 1 and any(c.isspace() for c in argv[0])
    d = _bg_path(ctx, a.key).parent
    d.mkdir(parents=True, exist_ok=True)
    log = d / f"{a.key}.{datetime.datetime.now().strftime('%Y%m%dT%H%M%S%f')}.log"
    with open(log, "wb") as f:
        p = subprocess.Popen(argv[0] if shell else argv, shell=shell, stdin=subprocess.DEVNULL, stdout=f,
                             stderr=subprocess.STDOUT, start_new_session=True)
    rec = {"pid": p.pid, "pid_start": proc_start_time(p.pid), "cmd": " ".join(argv)[:500], "cwd": os.getcwd(),
           "log": str(log), "started_at": now_iso()}
    with _guard(ctx, ".bg.guard"):
        cur = read_json(_bg_path(ctx, a.key)) or {}
        cur["items"] = (cur.get("items") or [])[-50:] + [rec]
        write_json(_bg_path(ctx, a.key), cur)
    print("STATUS=ok")
    print(f"PID={p.pid}")
    print(f"LOG={log}")
    print(f"NEXT=用完执行 {SH_CMD} leftovers {a.key} --stop")
    return 0


def _named_containers(ctx, key: str) -> list:
    """[(container, compose project)] whose name or project matches story_env_names."""
    pats = ctx.config.get("story_env_names") or []
    docker = shutil.which("docker")
    m = re.match(r"(\d+)-(\d+[a-z]?)", key)
    if not pats or not docker or not m:
        return []
    e, s = m.group(1), m.group(2)
    globs = [str(x).replace("{key}", key).replace("{epic}", e).replace("{seq}", s) for x in pats]
    try:
        r = subprocess.run([docker, "ps", "--format", '{{.Names}}\t{{.Label "com.docker.compose.project"}}'],
                           capture_output=True, text=True, timeout=15)
    except (OSError, subprocess.SubprocessError):
        return []
    out = []
    for ln in r.stdout.splitlines() if r.returncode == 0 else []:
        name, _, proj = ln.partition("\t")
        if any(fnmatch.fnmatchcase(x, g) for x in (name, proj) if x for g in globs):
            out.append((name, proj))
    return out


def _leftovers(ctx, key: str, stop: bool) -> int:
    n = 0
    for r in bg_live(ctx, key):
        if stop:
            kill_group(int(r["pid"]), r.get("pid_start") if proc_matches(int(r["pid"]), r.get("pid_start")) else None)
            for _ in range(20):      # the kernel may need a moment to drop the group
                if not _group_alive(r):
                    break
                time.sleep(0.1)
            state = "没有停掉" if _group_alive(r) else "已结束"
        else:
            state = "还在跑"
        n += state != "已结束"
        print(f"LEFTOVER_PROCESS={r['pid']} {state}：{r['cmd'][:200]}（{r.get('started_at', '')} 起，日志 {r.get('log')}）")
    seen = set()
    for name, proj in _named_containers(ctx, key):
        n += 1
        print(f"LEFTOVER_CONTAINER={name}" + (f"（compose 项目 {proj}）" if proj else ""))
        seen.add(proj or name)
    if seen:
        print(f"WARN=还有以这条 story 命名的容器在跑：{'、'.join(sorted(seen))}。确认没人用之后停掉："
              + "；".join(f"docker compose -p {x} down" if x in {p for _n, p in _named_containers(ctx, key)} else f"docker stop {x}"
                         for x in sorted(seen)))
    return n


def cmd_leftovers(ctx, a):
    """What a story still has running at close-out. --stop ends the commands recorded by
    `bg`; containers are only listed."""
    n = _leftovers(ctx, a.key, a.stop)
    lane = ctx.lane(a.key) or {}
    if lane.get("worktree"):
        _print_orphans(Path(lane["worktree"]))
    print("STATUS=ok")
    print(f"LEFTOVERS={n}")
    return 0


def _remove_worktree(ctx, lane, force_branch: bool):
    wt = Path(lane["worktree"])
    if wt.exists():
        _leftovers(ctx, lane["key"], stop=True)   # nothing of this lane may outlive its directory
        _close_codex_broker(ctx, wt)
        r = git(["worktree", "remove", "--force", str(wt)], cwd=ctx.root)
        if r.returncode != 0:
            print(f"WARN=worktree remove 失败：{r.stderr.strip()}")
    git(["worktree", "prune"], cwd=ctx.root)
    r = git(["branch", "-D" if force_branch else "-d", lane["branch"]], cwd=ctx.root)
    if r.returncode != 0 and "not found" not in r.stderr:
        print(f"WARN=删除分支 {lane['branch']} 失败：{r.stderr.strip()}")


def cmd_cleanup(ctx, a):
    lane = ctx.lane(a.key)
    if not lane:
        die(f"lane {a.key} 不存在")
    if lane.get("phase") != "done":
        die(f"lane {a.key} phase={lane.get('phase')}，只有 done 能 cleanup")
    for p in keep_patches(ctx, a.key):   # the story is merged: its bad_spec keep patches served their turn
        try:
            p.unlink()
        except OSError:
            pass
    if ctx.config.get("keep_worktrees"):
        print("STATUS=skip")
        print("REASON=keep_worktrees=true")
        return 0
    _lane_cleanup_hook(ctx, lane)
    sub_cands = _submodule_branch_candidates(ctx, lane)
    _remove_worktree(ctx, lane, force_branch=False)
    _delete_submodule_branches(ctx, lane, sub_cands)
    lane["cleaned_at"] = now_iso()
    ctx.save_lane(lane)
    print("STATUS=ok")
    return 0


def cmd_abandon(ctx, a):
    if not a.yes:
        die("abandon 会删除 worktree、分支和本 story 未 done 的 harness tag，需要 --yes（先征得用户同意）")
    lane = ctx.lane(a.key)
    if not lane:
        die(f"lane {a.key} 不存在")
    if lane.get("phase") in ("merged", "done"):
        die(f"lane {a.key} 已合入 sprint 分支（phase={lane.get('phase')}），不能 abandon")
    if op_live(lane.get("op")):
        print("STATUS=busy")
        print(f"REASON=lane {a.key} 的 {lane['op'].get('name')} 正在运行（pid {lane['op'].get('pid')}），等它结束再 abandon")
        return EXIT_BUSY
    _reap_dead_op(lane)
    if lane.get("foreign"):
        # the branch / directory existed before this lane: not ours to delete
        lane["phase"] = "abandoned"
        lane["abandoned_at"] = now_iso()
        ctx.save_lane(lane)
        print("STATUS=ok")
        print("NOTE=这一路的分支 / 目录不是 super-harness 建的，没有删除")
        return 0
    wt = Path(lane["worktree"])
    if wt.exists() and _rebase_in_progress(wt):
        git(["rebase", "--abort"], cwd=wt)
    for _t, tb in lane.get("carry", []):
        git(["branch", "-D", tb], cwd=ctx.root)
    if wt.exists():
        _lane_cleanup_hook(ctx, lane)
    _remove_worktree(ctx, lane, force_branch=True)
    tags = harness_tags(ctx).get(a.key, set())
    if "done" not in tags:
        for t in sorted(tags):
            git(["tag", "-d", f"harness/{a.key}/{t}"], cwd=ctx.root)
            print(f"DELETED_TAG=harness/{a.key}/{t}")
    lane["phase"] = "abandoned"
    lane["abandoned_at"] = now_iso()
    ctx.save_lane(lane)
    print("STATUS=ok")
    _release_resources(ctx)
    return 0


def cmd_post_epic(ctx, a):
    """Run parallel.yaml `post_epic_command` once for epic N, after its retro and
    while no lane is working (issue #26: e.g. clearing a shared build cache that
    a running lane would still be using). With lanes still running it is queued:
    tick stops handing out new workers and returns next_action=post-epic once
    they are gone."""
    cmd = str(ctx.config.get("post_epic_command") or "").strip()
    epic = str(a.epic)
    st = _post_epic_state(ctx)
    if not cmd:
        print("STATUS=skip")
        print("REASON=parallel.yaml 没有配 post_epic_command")
        return 0
    if epic in st["done"]:
        print("STATUS=skip")
        print(f"REASON=epic {epic} 的 post_epic_command 已经执行过")
        return 0
    lanes = ctx.all_lanes()
    busy = sorted(k for k, l in lanes.items() if lane_stage(ctx, l)[0] == "working" or op_live(l.get("op")))
    if busy:
        if epic not in st["pending"]:
            st["pending"].append(epic)
            write_json(ctx.state / POST_EPIC_FILE, st)
        print("STATUS=deferred")
        print(f"REASON=还有 {len(busy)} 路在跑（{', '.join(busy)}），等它们结束再执行；在这之前不再启动新的 worker")
        return 0
    ok = _run_hook(ctx, "post_epic_command", cmd, None, {"SUPERH_EPIC": epic})
    st = _post_epic_state(ctx)
    st["pending"] = [e for e in st["pending"] if e != epic]
    st["done"].append(epic)
    st.setdefault("results", {})[epic] = {"ok": ok, "at": now_iso()}
    write_json(ctx.state / POST_EPIC_FILE, st)
    print("STATUS=ok")
    print(f"POST_EPIC={'ok' if ok else 'failed'}")
    return 0


# issue #45 (1): the merge gate per lane only covers what that lane's verify_command
# covers, and a lane that wasn't rebased may skip it. parallel.yaml
# `epic_verify_command` (e.g. the full test suite) runs once in the main worktree
# after the last story of an epic is closed and before its retro: tick hands out
# next_action=epic-verify while the epic has no result. The result, together with
# what the epic's lanes left at merge (verification the worker didn't finish,
# commits the rebase changed), goes into a file the retro reads. A failure halts
# nothing; it shows on the board and in that file.

EPIC_VERIFY_FILE = "epic_verify.json"
EPIC_VERIFY_DIR = "epic-verify"


def _epic_verify_state(ctx) -> dict:
    d = read_json(ctx.state / EPIC_VERIFY_FILE)
    if not isinstance(d, dict):
        d = {}
    d.setdefault("results", {})
    d.setdefault("attempts", {})
    return d


def epic_verify_path(ctx, epic) -> Path:
    return ctx.state / EPIC_VERIFY_DIR / f"epic-{epic}.md"


def _conflict_text(lane) -> str:
    """`src/a.go，和 18-2-b 冲突，交给合流冲突子 agent` per conflict of the lane (issue #52)."""
    out = []
    for c in lane.get("conflicts") or []:
        who = "由人处理" if c.get("merge_fix") == "person" else "交给合流冲突子 agent"
        out.append("、".join(c.get("files") or []) + (f"，和 {'、'.join(c['with'])} 冲突" if c.get("with") else "") + f"，{who}")
    return "；".join(out)


# issue #49: two lanes run side by side cannot read each other's spec, so each may
# hand the same piece of work to the other. Compared when one of them is merged:
# this lane's `deferred:` names the other story, and the other spec (its `deferred:`
# or its text, "归 Story 17.4") names this one.

def _mutual_defers(ctx, lane, wt: Path) -> list:
    hs = _harness_spec_mod()
    if not hasattr(hs, "deferred_handoffs"):
        return []
    key = lane["key"]
    own = hs.short_id(key)
    rel = _lane_spec(ctx, key, wt)
    if not own or not rel or not (wt / rel).is_file():
        return []
    out = []
    for item in hs.deferred_items(key, str(wt / rel)):
        for sid in hs.deferred_handoffs(item, own):
            other = next((l for k, l in ctx.all_lanes().items() if k != key and hs.short_id(k) == sid
                          and l.get("phase") != "abandoned"), None)
            if not other:
                continue
            for root in (Path(other.get("worktree") or "/nonexistent"), ctx.root):
                orel = _lane_spec(ctx, other["key"], root) if root.is_dir() else None
                if not orel or not (root / orel).is_file():
                    continue
                back = [str(i.get("summary") or "") for i in hs.deferred_items(other["key"], str(root / orel))
                        if own in hs.deferred_handoffs(i, sid)]
                body = (root / orel).read_text(encoding="utf-8", errors="replace")
                back += [ln.strip() for ln in re.sub(r"(?s)\A---\n.*?\n---\n", "", body).splitlines()
                         if own in hs.deferred_handoffs({"summary": ln}, sid)]
                if back:
                    out.append({"with": other["key"], "mine": str(item.get("summary") or "")[:160], "theirs": back[0][:160]})
                break
    return out


def _check_mutual_defers(ctx, lane, wt: Path):
    try:
        found = _mutual_defers(ctx, lane, wt)
    except (ImportError, OSError):
        return
    lane["mutual_defer"] = found
    ctx.save_lane(lane)
    for m in found:
        print(f"MUTUAL_DEFER={m['with']}：本路「{m['mine']}」，对方「{m['theirs']}」")
        print(f"WARN=这一路和 {m['with']} 把延后项互相交给了对方，可能两边都没做，要指定一方；看板和 epic 合流记录里也列着")


def _deferred_notes(ctx, lane) -> list:
    out = [f"和 {m['with']} 把延后项互相交给对方：本路「{m['mine']}」，对方「{m['theirs']}」"
           for m in lane.get("mutual_defer") or []]
    # build-sync marks an item whose target story was closed already (needs-review + this history line)
    try:
        text = (ctx.root / ctx.artifacts_rel() / LEDGER_UNION[0]).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return out
    parts = str(lane["key"]).split("-")
    for fid, block in _fu_blocks(text)[0].items():
        if len(parts) > 1 and fid.startswith(f"FU-{parts[0]}.{parts[1]}.B") and "[status:needs-review]" in block[0] \
                and any("by build-sync — 交给的 Story" in ln for ln in block):
            out.append(f"{fid} 交给的 story 在导入时已经收口：{block[0].split(' — ', 1)[-1][:120]}")
    return out


def _lane_merge_notes(lane) -> list:
    """What a merged lane left for the epic retro."""
    out = []
    wv = lane.get("worker_verify") or {}
    if wv.get("status") == "incomplete":
        vr = lane.get("verify_result") or ""
        tail = {"passed": "合流时 verify_command 补跑通过",
                "skipped-unset": "没配 verify_command，合流时没有补跑"}.get(vr, f"合流验证 {vr or '还没有结果'}")
        out.append(f"worker 说 B1 的验证没跑完（{wv.get('note') or '没写明'}）；{tail}")
    ch = lane.get("rewritten_changed") or []
    if ch:
        out.append(f"rebase 时改了 {len(ch)} 个提交（spec 末尾的提交对应表里标着「变了」）")
    return out


def _write_epic_verify_file(ctx, epic: str, rec: dict, output: str = "") -> Path:
    lanes = sorted((k, l) for k, l in ctx.all_lanes().items()
                   if str(epic_of(k)) == epic and l.get("phase") != "abandoned")
    zh = {"passed": "通过", "failed": "没通过", "timeout": "超时", "interrupted": "连续被打断，没有跑完",
          "env-failed": "环境没就绪，没有运行", "skipped-unset": "没配 epic_verify_command",
          "not-run": "还没有运行"}
    st = rec.get("status", "")
    lines = [f"# epic {epic} 合流后验证（super-harness）", "",
             f"epic {epic} 的最后一路收口之后、retro 之前生成。验证没通过，或者下表里有没补跑的验证、"
             "rebase 时改过内容的提交，retro 都写进发现，写明是哪条 story、哪些测试。", "",
             f"- epic_verify_command：{'`' + rec['cmd'] + '`' if rec.get('cmd') else '没配'}",
             f"- 结果：{zh.get(st, st)}{'（' + rec['detail'] + '）' if rec.get('detail') else ''}"]
    if rec.get("sprint_head"):
        lines.append(f"- sprint 分支：{rec.get('sprint_branch', '')} @ {rec['sprint_head'][:12]}")
    if rec.get("at"):
        lines.append(f"- 时间：{rec['at']}" + (f"，用时 {rec['seconds']} 秒" if rec.get("seconds") is not None else ""))
    lines += ["", "## 各路合流记录", "",
              "「rebase 时内容变了的提交」只算改动行变了的代码提交。「无」不等于 rebase 什么都没动：账本由脚本合并、"
              "改动行没变但旁边多了别人的改动、解过冲突的，看后面三列；要细看时用 "
              "`git range-diff <旧>~1..<旧> <新>~1..<新>`，新旧 hash 的对应表在各 spec 末尾。", ""]
    if lanes:
        lines += ["| story | 合流验证（verify_command） | worker 回报的验证 | rebase 时内容变了的提交 | integrate hook | "
                  "只有上下文变了的提交 | rebase 时脚本处理过的文件 | 合流冲突 |",
                  "|---|---|---|---|---|---|---|---|"]
        for k, l in lanes:
            wv = l.get("worker_verify") or {}
            wtxt = f"没跑完：{wv.get('note') or '没写明'}" if wv.get("status") == "incomplete" else "跑完"
            ch = l.get("rewritten_changed") or []
            chtxt = "、".join(c["new"][:12] for c in ch) if ch else "无"
            cell = lambda t: str(t).replace("|", "/").replace("\n", " ")[:300]  # noqa: E731
            near = "、".join(f"{c['new'][:12]}（{'、'.join(c.get('files') or [])}）" for c in l.get("rewritten_context") or [])
            auto = "、".join(dict.fromkeys(n.split(":", 1)[1].strip() for n in l.get("notes") or []
                                          if str(n).startswith("auto-resolved:")))
            lines.append(f"| {k} | {cell(l.get('verify_result') or '没有记录')} | {cell(wtxt)} | {chtxt} | "
                         f"{'改了 lane' if l.get('hook_changed') else '-'} | {cell(near) or '无'} | {cell(auto) or '无'} | "
                         f"{cell(_conflict_text(l)) or '无'} |")
        notes = [(k, n) for k, l in lanes for n in _deferred_notes(ctx, l)]
        if notes:
            lines += ["", "## 可能没人做的延后项（issue #49）", ""] + [f"- {k}：{n}" for k, n in notes]
    else:
        lines.append("（没有这个 epic 的 lane 记录）")
    if output:
        lines += ["", "## 输出（末尾）", "", "```text", output.rstrip(), "```"]
    path = epic_verify_path(ctx, epic)
    path.parent.mkdir(parents=True, exist_ok=True)
    write_atomic(path, "\n".join(lines) + "\n")
    return path


def cmd_epic_verify(ctx, a):
    epic = str(a.epic).strip()
    cmd = str(ctx.config.get("epic_verify_command") or "").strip()
    st = _epic_verify_state(ctx)
    path = epic_verify_path(ctx, epic)
    done = st["results"].get(epic)
    if done and path.is_file():
        print("STATUS=skip")
        print(f"REASON=epic {epic} 已经验证过（{done.get('at', '')}）")
        print(f"EPIC_VERIFY={done.get('status')}")
        print(f"EPIC_VERIFY_FILE={path}")
        return 0
    if not cmd or a.notes_only:
        status = "skipped-unset" if not cmd else "not-run"
        _write_epic_verify_file(ctx, epic, {"status": status, "cmd": cmd, "at": now_iso()})
        print("STATUS=ok")
        print(f"EPIC_VERIFY={status}")
        print(f"EPIC_VERIFY_FILE={path}")
        return 0
    op = st.get("op") or {}
    if op_live(op):
        print("STATUS=busy")
        print(f"REASON=epic {op.get('epic')} 的 epic-verify 正在运行（pid {op.get('pid')}），等它结束")
        return EXIT_BUSY
    if op:
        # the previous run was killed: end what it left behind, count it
        if op.get("pgid"):
            kill_group(op["pgid"], op.get("pgid_start"))
        st.pop("op", None)
        e = str(op.get("epic") or epic)
        st["attempts"][e] = int(st["attempts"].get(e) or 0) + 1
        write_json(ctx.state / EPIC_VERIFY_FILE, st)
        print(f"NOTE=上次 epic {e} 的 epic-verify 在运行中被打断（第 {st['attempts'][e]} 次）")
    sb = ctx.sprint_branch()
    head, _dirty = main_status(ctx)
    if head != sb:
        die(f"主 worktree 不在 sprint 分支（当前 {head!r}，应为 {sb!r}）")
    sprint_head = git(["rev-parse", sb], cwd=ctx.root).stdout.strip()
    rec = {"status": "", "cmd": cmd, "sprint_branch": sb, "sprint_head": sprint_head}
    output = ""
    if int(st["attempts"].get(epic) or 0) > MAX_INTERRUPTS:
        rec.update(status="interrupted", detail=f"被打断 {st['attempts'][epic]} 次，不再重跑")
    else:
        env_state = _ensure_env(ctx, None)
        if not env_state["ok"]:
            rec.update(status="env-failed", detail=env_state["detail"])
            output = env_state["output"]
    if not rec["status"]:
        st["op"] = dict(op_record("epic-verify"), epic=epic)
        write_json(ctx.state / EPIC_VERIFY_FILE, st)

        def on_start(pid, start):
            cur = _epic_verify_state(ctx)
            if cur.get("op"):
                cur["op"].update(pgid=pid, pgid_start=start)
                write_json(ctx.state / EPIC_VERIFY_FILE, cur)

        keys = sorted(k for k in ctx.all_lanes() if str(epic_of(k)) == epic)
        env = dict(os.environ, SUPERH_EPIC=epic, SUPERH_MAIN_ROOT=str(ctx.root), SUPERH_SPRINT_HEAD=sprint_head,
                   SUPERH_EPIC_KEYS="\n".join(keys))
        timeout = int(ctx.config.get("epic_verify_timeout_sec") or 0) or None
        t0 = time.time()
        try:
            with build_slot(ctx, f"epic-{epic}", cmd,
                            on_wait=lambda s: print(f"BUILD_SLOT=waiting（build_slots={s['max']}）")) as slot:
                venv = dict(env, SUPERH_BUILD_SLOT=str(slot)) if slot is not None else env
                pr = run_group(["sh", "-c", cmd], cwd=ctx.root, env=venv, timeout=timeout, on_start=on_start)
            output = (pr["out"] + pr["err"])[-12000:]
            if pr["timed_out"]:
                rec.update(status="timeout", detail=f"超过 {timeout} 秒，整个进程组已结束")
            elif pr["rc"] != 0:
                rec.update(status="failed", detail=f"exit={pr['rc']}")
            else:
                rec["status"] = "passed"
        except BuildSlotTimeout as e:
            rec.update(status="failed", detail=f"没有运行：{e}")
        rec["seconds"] = int(time.time() - t0)
    rec["at"] = now_iso()
    st = _epic_verify_state(ctx)
    st.pop("op", None)
    st["attempts"].pop(epic, None)
    st["results"][epic] = {k: v for k, v in rec.items() if k != "cmd"}
    write_json(ctx.state / EPIC_VERIFY_FILE, st)
    _write_epic_verify_file(ctx, epic, rec, output)
    print("STATUS=ok")
    print(f"EPIC_VERIFY={rec['status']}")
    print(f"EPIC_VERIFY_FILE={path}")
    if rec["status"] != "passed":
        print(f"WARN=epic {epic} 的 epic_verify_command 没通过（{rec.get('detail') or rec['status']}），"
              "不停止运行；retro 会读结果文件")
    return 0


def cmd_doctor(ctx, _a):
    """Read-only: will copy_paths / link_paths leave a fresh lane worktree clean?"""
    problems = []
    for rel in ctx.config.get("copy_paths") or []:
        rel = rel.rstrip("/")
        if not (ctx.root / rel).exists():
            print(f"SKIP={rel}（主 worktree 里不存在）")
            continue
        r = git(["status", "--porcelain", "-uall", "--", rel], cwd=ctx.root)
        loose = [ln[3:] for ln in r.stdout.splitlines() if ln.startswith("?? ")]
        tracked = bool(git(["ls-files", "--", rel], cwd=ctx.root).stdout.strip())
        if loose:
            # the tracked configs need a commit, not an ignore rule
            for c in [p for p in loose if p in HARNESS_TRACKED_CONFIGS]:
                problems.append(c)
                print(f"PROBLEM={c}：配置文件还没提交，复制进 lane 后 lane 会是脏的；git add 后提交")
            loose = [p for p in loose if p not in HARNESS_TRACKED_CONFIGS]
        if loose:
            problems.append(rel)
            print(f"PROBLEM={rel}：有未跟踪且未被忽略的文件（{', '.join(loose[:3])}），复制进 lane 后 lane 会是脏的")
        elif rel not in problems and not any(p.startswith(rel + "/") for p in problems):
            print(f"OK={rel}（{'已入库' if tracked else '被 .gitignore 忽略，开 lane 时复制'}）")
    skills = ctx.root / ".claude" / "skills"
    agents = ".agents/skills"
    if skills.is_dir() and any(p.is_symlink() and f"{agents}/" in os.readlink(p) for p in skills.iterdir()) \
            and agents not in [p.rstrip("/") for p in ctx.config.get("copy_paths") or []] \
            and not git(["ls-files", "--", agents], cwd=ctx.root).stdout.strip():
        print(f"PROBLEM={agents}：.claude/skills 里是指向它的链接，它没入库，也不在 parallel.yaml 的 copy_paths 里，"
              f"lane 里会是断链。把 `{agents}` 加进 copy_paths")
        links_broken = True
    else:
        links_broken = False
    gi = ctx.root / ".gitignore"
    gi_lines = {ln.strip() for ln in gi.read_text(encoding="utf-8").splitlines()} if gi.exists() else set()
    for rel in ctx.config.get("link_paths") or []:
        rel = rel.rstrip("/")
        if not (ctx.root / rel).exists():
            print(f"SKIP={rel}（主 worktree 里不存在）")
            continue
        if git(["ls-files", "--", rel], cwd=ctx.root).stdout.strip():
            print(f"OK={rel}（已入库，lane 里自带，不会软链）")
        elif {rel, f"/{rel}"} & gi_lines:
            print(f"OK={rel}（.gitignore 有不带斜杠的规则，软链会被忽略）")
        else:
            problems.append(rel)
            print(f"PROBLEM={rel}：软链需要 .gitignore 里有不带结尾斜杠的规则（`{rel}/` 匹配不到软链）")
    for ln in _gitignore_hint(problems):
        print(ln)
    if ctx.legacy_config.parent.exists():
        print("WARN=.claude/super-harness/ 是 super-harness 0.1.0 的旧目录，0.2.0 起不再读取"
              "（配置已改用 .claude/harness/parallel.yaml），确认新配置无误后可以删除")
    for w in _submodule_config_warnings(ctx):
        print(f"WARN={w}")
    print("STATUS=" + ("attention" if problems or links_broken else "ok"))
    return 0


def _closeout_leftovers(ctx, dirty_lines):
    """Dirty paths an interrupted close-out sync step (run.md §4, NEXT=sync) leaves
    behind: the marker written before build-sync, and what build-sync stages before
    the commit. Returns (keys, ok) — ok only if EVERY dirty path is one of those
    files for a merged lane that has no done tag yet."""
    art = ctx.artifacts_rel().rstrip("/")
    allowed = {}
    for key, lane in ctx.all_lanes().items():
        if lane.get("phase") != "merged":
            continue
        if "done" in harness_tags(ctx).get(key, set()):
            continue
        for name in (ctx.sprint_file().name, "deferred-work.md", f"{key}.codex-skipped.json"):
            allowed.setdefault(f"{art}/{name}", set()).add(key)
        if _bmad().is_v7(ctx.root):     # build-sync marks the ticket done in its build record
            rec = _bmad().record_path(ctx.root, key)
            if rec:
                allowed.setdefault(rec, set()).add(key)
    keys = set()
    for ln in dirty_lines:
        path = ln[3:].strip().strip('"')
        if path not in allowed:
            return sorted(keys), False
        keys |= allowed[path]
    return sorted(keys), bool(dirty_lines)


def cmd_end_run(ctx, _a):
    """Release the dispatcher lock (run.md §7 / §8 / §9)."""
    with _lock_guard(ctx):
        lk = read_json(ctx.state / LOCK_FILE)
        if lk and not _same_owner(lk, lock_owner()) and _lock_live(lk):
            _print_locked(lk, "锁不属于本会话，没有释放")
            return EXIT_BUSY
        try:
            (ctx.state / LOCK_FILE).unlink()
        except FileNotFoundError:
            pass
    print("STATUS=ok")
    down = str(ctx.config.get("env_down_command") or "").strip()
    if getattr(_a, "finished", False) and down:
        r = _env_run(ctx, down, None, int(ctx.config.get("env_timeout_sec") or 600))
        if r["timed_out"] or r["rc"] != 0:
            print(f"ENV_DOWN=failed（{'超时' if r['timed_out'] else 'exit=' + str(r['rc'])}）")
            print(f"WARN=env_down_command 没有成功，环境可能还开着：{(r['out'] + r['err']).strip()[-300:]}")
        else:
            print("ENV_DOWN=ok")
    if getattr(_a, "finished", False):
        _release_resources(ctx, all_of_them=True)
    n = len(_pending(ctx))
    if n:
        print(f"DECISIONS_PENDING={n}")
    return 0


def cmd_start_run(ctx, a):
    """Take the dispatcher lock, pin the sprint branch for this run (the branch the
    main worktree is on)."""
    me = lock_owner()
    with _lock_guard(ctx):
        lk = read_json(ctx.state / LOCK_FILE)
        if lk and not _same_owner(lk, me) and _lock_live(lk) and not a.take_over:
            _print_locked(lk, "本会话不能同时调度")
            return EXIT_BUSY
        if lk and not _same_owner(lk, me):
            print(f"LOCK_RECLAIMED={'taken-over' if _lock_live(lk) else 'stale'} pid={lk.get('pid')}")
        if not _same_owner(lk, me):
            write_json(ctx.state / LOCK_FILE, dict(me, acquired_at=now_iso()))
    head, dirty = main_status(ctx)
    if not head:
        die("主 worktree 处于 detached HEAD，先切到 sprint 分支")
    info = ctx.run_info()
    if info.get("sprint_branch") and info["sprint_branch"] != head and not a.force:
        die(f"上次运行固定的 sprint 分支是 {info['sprint_branch']!r}，当前在 {head!r}。"
            f"切回去，或确认无在飞 lane 后加 --force 改用当前分支")
    if info.get("sprint_branch") != head:
        info = {"sprint_branch": head, "started_at": now_iso()}
    if a.epic:
        try:
            info["epics"] = parse_epic_scope(" ".join(a.epic))
        except ValueError as e:
            die(f"--epic 写法不对：{e}", "HINT=写成 --epic 3、--epic 1-3 或 --epic 1,2,5")
    elif a.all_epics:
        info.pop("epics", None)
    if a.slots is not None:
        if a.slots < 1:
            die("--slots 至少为 1")
        info["max_slots"] = a.slots
    elif a.reset_slots:
        info.pop("max_slots", None)
    info["last_tick_at"] = now_iso()
    write_json(ctx.state / "run.json", info)
    print("STATUS=ok")
    print(f"SPRINT_BRANCH={head}")
    if not dirty:
        print("MAIN_CLEAN=true")
    else:
        keys, resumable = _closeout_leftovers(ctx, dirty)
        if resumable:
            # interrupted close-out: tick routes post-merge first and postmerge
            # resumes at NEXT=sync, whose build-sync commit absorbs these files
            print("MAIN_CLEAN=resumable")
            print(f"RESUMABLE_LANES={','.join(keys)}")
        else:
            print("MAIN_CLEAN=false")
        for d in dirty[:20]:
            print(f"DIRTY={d}")
    print(f"WORKTREE_ROOT={ctx.wt_root}")
    print(f"MAX_SLOTS={info.get('max_slots') or load_config(ctx.config_path)['max_slots']}")
    if info.get("epics"):
        print(f"SCOPE_EPICS={scope_text(info['epics'])}")
        try:
            stories, _ = parse_sprint(ctx.sprint_file())
            have = {epic_of(s["key"]) for s in stories}
            missing = [e for e in info["epics"] if e not in have]
            if missing:
                print(f"WARN=sprint-status.yaml 里没有 epic {scope_text(missing)} 的 story")
        except SystemExit:
            pass
    else:
        print("SCOPE_EPICS=all")
    wm = str(ctx.config.get("worker_model") or "")
    if wm:
        print(f"WORKER_MODEL={wm}")
    else:
        cur = _settings_model() or "默认"
        print(f"WORKER_MODEL=(跟随 settings：{cur})")
        print("WARN=parallel.yaml 的 worker_model 留空，worker 跟随 ~/.claude/settings.json 的 model"
              f"（现在是 {cur}）。别的仓库的会话执行一次 /model 就会改掉它，建议在 parallel.yaml 里写死，例如 worker_model: opus")
    for w in _submodule_config_warnings(ctx):
        print(f"WARN={w}")
    print(f"DECISION_MODE={ctx.config.get('decision_mode')}")
    print(f"BLOCKED_POLICY={ctx.config.get('blocked_policy')}")
    n = len(_pending(ctx))
    if n:
        print(f"DECISIONS_PENDING={n}")
    return 0


# ------------------------------------------------------------------------- main

# subcommands that change lanes / git state: refused while another live session
# holds the dispatcher lock (`report` is the worker's and stays open)
# (`report` and `reopen` are the worker's and stay open; `decide` / `confirm` only
# touch the decisions inbox, which has its own flock)
MUTATING = ("prepare", "launch", "integrate", "retry", "resume", "override", "mark", "cleanup", "abandon",
            "post-epic", "disk-cleanup", "regate", "epic-verify")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="superh.py", description="super-harness 调度层 CLI")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("env")
    p = sub.add_parser("plan"); p.add_argument("--json", action="store_true")
    sub.add_parser("tick")
    sub.add_parser("doctor")
    p = sub.add_parser("board"); p.add_argument("--json", action="store_true")
    p.add_argument("--full", action="store_true", help="待你确认栏显示问题、采用、备选、理由全文，不截断")
    p = sub.add_parser("start-run")
    p.add_argument("--force", action="store_true")
    p.add_argument("--slots", type=int, default=None, help="本次运行的并发数（覆盖 config.max_slots，写进 run.json）")
    p.add_argument("--reset-slots", action="store_true", help="清除上次 --slots 覆盖，回到 config.max_slots")
    p.add_argument("--take-over", action="store_true", help="接管另一个仍然活着的会话持有的调度锁（先征得用户同意）")
    p.add_argument("--epic", nargs="+", default=None,
                   help="本次运行只派发这些 epic 的 story：3、1-3、1~3、1,2,5（写进 run.json）")
    p.add_argument("--all-epics", action="store_true", help="清除上次 --epic 的范围")
    p = sub.add_parser("end-run")
    p.add_argument("--finished", action="store_true", help="sprint 跑完了：释放锁后执行 env_down_command")
    for name in ("prepare", "launch", "integrate", "postmerge", "cleanup"):
        p = sub.add_parser(name); p.add_argument("key")
    sub.choices["integrate"].add_argument(
        "--accept-rebase-check", action="store_true",
        help="接受没通过 rebase_commit_check_command 的改写提交，继续合流（issue #45）")
    p = sub.add_parser("retry"); p.add_argument("key", nargs="?", default="")
    p.add_argument("--reset", action="store_true",
                   help="lane 没有 commit 也没有 spec 时，丢掉 worktree 里没提交的半成品再重排")
    p.add_argument("--disk-full", action="store_true", help="重排所有磁盘写满的 lane")
    p.add_argument("--rate-limited", action="store_true", help="重排 tick 的 rate_retry 里到点可以续跑的限流 lane")
    p = sub.add_parser("rate-wait", help="阻塞到某一路限流 lane 可以续跑（后台运行）")
    p.add_argument("--timeout", default=str(RATE_WAIT_TIMEOUT_SEC)); p.add_argument("--interval", default="30")
    p = sub.add_parser("regate", help="retro_gate 兑现之后，把这一路 rebase 到 sprint 分支、恢复没提交的改动、挪 start tag")
    p.add_argument("key")
    p = sub.add_parser("disk", help="各分区的余量和 disk_min_free_gb"); p.add_argument("--json", action="store_true")
    sub.add_parser("disk-cleanup", help="余量不足、没有 lane 在跑时执行一次 disk_cleanup_command")
    p = sub.add_parser("mem", help="可用内存和 mem_min_available_gb"); p.add_argument("--json", action="store_true")
    p = sub.add_parser("mem-wait", help="阻塞到内存回来、可以重排下一路被回收的 lane（后台运行）")
    p.add_argument("--timeout", default=str(MEM_WAIT_TIMEOUT_SEC)); p.add_argument("--interval", default="10")
    p = sub.add_parser("build-slot", help="拿一个编译令牌（build_slots）再运行命令：build-slot -- <命令>")
    p.add_argument("--key", default="")
    p.add_argument("command", nargs=argparse.REMAINDER)
    p = sub.add_parser("bg", help="后台起一条命令并登记，收尾时能列出和结束它：bg <KEY> -- <命令>（issue #57）")
    p.add_argument("key"); p.add_argument("command", nargs=argparse.REMAINDER)
    p = sub.add_parser("leftovers", help="这条 story 留下的后台命令和容器；--stop 结束 bg 起的命令")
    p.add_argument("key"); p.add_argument("--stop", action="store_true")
    p = sub.add_parser("keep-patch", help="bad_spec 回环回退代码之前，把工作树改动存成 lanes/<KEY>.keep-<n>.patch")
    p.add_argument("key"); p.add_argument("--base", default="")
    p = sub.add_parser("flaky", help="记录按负载抖动处理的测试用例（用例名、输出摘录、load average）")
    p.add_argument("key", nargs="?", default="")
    p.add_argument("--test", action="append", default=[])
    p.add_argument("--excerpt", default=""); p.add_argument("--excerpt-file", default="")
    p.add_argument("--no-excerpt", default="", metavar="原因", help="失败输出确实没留下来时，写明原因")
    p.add_argument("--command", default=""); p.add_argument("--load", default="")
    p.add_argument("--list", action="store_true"); p.add_argument("--json", action="store_true")
    p.add_argument("--known", default="", help="把这个用例登记为已知抖动，看板不再提示")
    p.add_argument("--note", default="")
    p = sub.add_parser("submodule-branches", help="列出（--prune 删除）子模块里已经并入主线的 lane 分支")
    p.add_argument("--prune", action="store_true")
    p.add_argument("--remote", action="store_true", help="和 --prune 一起：也删子模块 remote 上已经并入主线的分支")
    p.add_argument("--fetch", action="store_true", help="先 fetch 子模块的各个 remote，再判断")
    p = sub.add_parser("submodule-update", help="主 worktree 的子模块检出和指针对不上时，重新 update（issue #40）")
    p = sub.add_parser("submodule-advance",
                       help="run-inline：B4 之后把子模块主线快进到父仓库的指针，按 push 配置推送（issue #41）")
    p.add_argument("--path", action="append", default=[], help="只处理这个子模块（可写多次）")
    p.add_argument("--no-fetch", action="store_true", help="不 fetch remote，按本地已有的远程跟踪分支判断")
    p = sub.add_parser("watch"); p.add_argument("key"); p.add_argument("--interval", default="5")
    p = sub.add_parser("report")
    p.add_argument("key")
    p.add_argument("--status", required=True, choices=["ready", "blocked", "failed", "quota", "disk_full"])
    p.add_argument("--summary", default="")
    p.add_argument("--codex-skip-reason", default="")
    p.add_argument("--followup-note", default="")
    p.add_argument("--unchecked-note", default="", help="spec 的 Tasks 有没勾的：哪几条、为什么不做（issue #63）")
    p.add_argument("--halt", default="")
    p.add_argument("--halt-file", default="")
    p.add_argument("--verify", choices=["complete", "incomplete"], default="complete",
                   help="incomplete：B1 的验证没跑完，合流时不论 rebase 与否都跑 verify_command（issue #45）")
    p.add_argument("--verify-note", "--note", dest="verify_note", default="", help="没跑的测试和原因")
    p = sub.add_parser("mark")
    p.add_argument("key")
    p.add_argument("--phase", choices=["done", "held"])
    p.add_argument("--reason", default="")
    p = sub.add_parser("abandon"); p.add_argument("key"); p.add_argument("--yes", action="store_true")
    p = sub.add_parser("reopen", help="worker：按推荐项代答 / 瞬态失败后重开 spec（pipeline.md §3.3）")
    p.add_argument("key")
    p.add_argument("--why", required=True)
    p.add_argument("--decisions-file", default="")
    p.add_argument("--kind", choices=["decision", "transient"], default=None)
    p.add_argument("--status", choices=list(SPEC_STATUSES), default=None)
    p = sub.add_parser("resume", help="把用户的决定写进 spec、提交、挪 tag，重新排队")
    p.add_argument("key")
    p.add_argument("--note", action="append", default=[])
    p.add_argument("--status", choices=list(SPEC_STATUSES), default=None)
    p = sub.add_parser("decide", help="调度者记一条自己按推荐项做的决定")
    p.add_argument("key", help="story key，调度层面的决定写 -")
    p.add_argument("--question", required=True)
    p.add_argument("--chosen", required=True)
    p.add_argument("--option", action="append", default=[])
    p.add_argument("--why", default="")
    p = sub.add_parser("decisions"); p.add_argument("--json", action="store_true"); p.add_argument("--all", action="store_true")
    p = sub.add_parser("post-epic", help="epic retro 之后执行 parallel.yaml 的 post_epic_command")
    p.add_argument("epic")
    p = sub.add_parser("epic-verify", help="epic 最后一路收口之后、retro 之前跑 epic_verify_command（issue #45）")
    p.add_argument("epic")
    p.add_argument("--notes-only", action="store_true", help="不跑命令，只写各路的合流记录（retro 之前用）")
    p = sub.add_parser("spec-decisions", help="把 spec 里列为待用户确认的取舍导入收件箱")
    p.add_argument("key")
    p.add_argument("--spec", default="")
    p = sub.add_parser("confirm")
    p.add_argument("ids", nargs="*")
    p.add_argument("--all", action="store_true")
    p.add_argument("--key", default="")
    p = sub.add_parser("override")
    p.add_argument("id")
    p.add_argument("--answer", required=True)
    p.add_argument("--yes", action="store_true")
    a = ap.parse_args(argv)
    # line-buffered: prepare / integrate run in the background and may be killed;
    # whatever they printed up to that point should be in the output file
    try:
        sys.stdout.reconfigure(line_buffering=True)
    except (AttributeError, ValueError):
        pass
    if a.cmd == "build-slot":
        # the worker's shell may stand anywhere (a subdirectory, /tmp): find the
        # repository through the lane, and never let a missing one stop the build
        try:
            ctx = _ctx_for_build_slot()
        except SystemExit:
            argv = list(a.command or [])
            argv = argv[1:] if argv[:1] == ["--"] else argv
            if not argv:
                raise
            shell = len(argv) == 1 and any(c.isspace() for c in argv[0])
            return _run_forwarding(argv[0] if shell else argv, shell)
        return cmd_build_slot(ctx, a)
    ctx = Ctx()
    if a.cmd in MUTATING:
        check_lock(ctx, f"不能在这里执行 {a.cmd}")
    if a.cmd in DETACHED_CMDS and not os.environ.get("SUPERH_DETACHED") and not os.environ.get("SUPERH_NO_DETACH"):
        return _run_detached(ctx, a, list(sys.argv[1:] if argv is None else argv))
    fn = {
        "env": cmd_env, "doctor": cmd_doctor, "plan": cmd_plan, "tick": cmd_tick, "board": cmd_board, "start-run": cmd_start_run,
        "prepare": cmd_prepare, "launch": cmd_launch, "report": cmd_report, "integrate": cmd_integrate, "postmerge": cmd_postmerge,
        "mark": cmd_mark, "retry": cmd_retry, "cleanup": cmd_cleanup, "abandon": cmd_abandon,
        "end-run": cmd_end_run, "watch": cmd_watch, "reopen": cmd_reopen, "resume": cmd_resume,
        "decide": cmd_decide, "decisions": cmd_decisions, "confirm": cmd_confirm, "override": cmd_override,
        "spec-decisions": cmd_spec_decisions, "post-epic": cmd_post_epic, "epic-verify": cmd_epic_verify,
        "disk": cmd_disk, "disk-cleanup": cmd_disk_cleanup, "mem": cmd_mem, "mem-wait": cmd_mem_wait,
        "rate-wait": cmd_rate_wait, "regate": cmd_regate,
        "build-slot": cmd_build_slot, "keep-patch": cmd_keep_patch, "flaky": cmd_flaky,
        "bg": cmd_bg, "leftovers": cmd_leftovers,
        "submodule-branches": cmd_submodule_branches,
        "submodule-update": cmd_submodule_update, "submodule-advance": cmd_submodule_advance,
    }[a.cmd]
    try:
        return fn(ctx, a)
    except _bmad().BmadError as e:
        die(f"读不了 ticket 树：{e}")
    except Interrupted as e:
        # a child process group was running; run_group already killed it
        print("STATUS=halt")
        print(f"REASON=被信号 {e.signum} 中断（子进程组已结束）")
        return 128 + e.signum


if __name__ == "__main__":
    sys.exit(main())
