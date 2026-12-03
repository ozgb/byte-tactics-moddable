"""Remove worktrees once their work has merged (docs/team.md, "Directories").

    tools/worktree.sh --remove 12              # every worktree of issue #12
    tools/worktree.sh --remove --pr 48         # the review worktree of pull request #48
    tools/worktree.sh --prune                  # every worktree of the clone whose work is done
    tools/worktree.sh --prune --dry-run        # the same list and total, changing nothing
    uv run tools/test_worktree_remove.py       # tests, on throwaway repositories

A worktree is a registered one that sits directly in a `.worktrees` directory of the clone and is named
issue-<N> or review-<PR>, with or without a suffix (review-tip stays). The other registered worktrees inside
it (the reference checkouts under build/reference, and any made by hand) are judged and removed with it.
It is kept when:

  * its name is neither, it is locked, or its directory is not a registered worktree;
  * its issue is not closed, or a pull request of the issue (or the reviewed one) is open;
  * it, or a worktree inside it, has uncommitted changes to tracked files, untracked files git does not
    ignore, or files hidden from `git status` (assume-unchanged, skip-worktree), or the inner one is locked;
  * it, or a worktree inside it, has commits that are neither on a branch of origin nor in a merged pull
    request's head (a review worktree may also sit at its own pull request's head);
  * a process has its directory, its program, an open file or an argument in it;
  * it holds another worktree in a nested `.worktrees` that stays;
  * it holds a repository of its own (a clone or a bare one) with uncommitted or untracked files, a stash,
    a commit under any of its refs or worktrees that none of its remote-tracking refs has (a fetched tag on
    no remote branch counts), or a worktree outside the one being removed; or a worktree of another
    repository with uncommitted work or a HEAD on no branch, tag or remote of it.

A commit listed in a repository's `shallow` file was fetched, not made there, so it is not unpushed: the
untouched `git clone --depth 1 --branch <tag>` that tools/coverage_runtime.sh makes (build/compiler-rt) does
not keep a worktree. A commit made on top of it, and every other check, still do.

One exception: the detached checkouts tools/reference.py makes (build/reference/branch, HEAD or a commit
hash inside a worktree) are its to discard, since it forces a checkout and cleans before it builds in one
again. Their changed and untracked files do not keep a worktree; their commits do.

A removal is `git worktree remove --force`: ignored build output goes with the worktree, and a symlink is
removed without touching what it points to. Branches are never deleted. A registration whose directory is
gone is pruned, unless it is locked, its directory is outside the clone (it may only be out of sight), it
has a branch checked out outside `.worktrees`, its issue or pull request is open, it has staged changes, or
its detached HEAD is on no branch, tag or remote.

Neither a run nor a dry run fetches: origin's branches are read with `git ls-remote`, and a branch whose tip
this clone does not have vouches for nothing (`git fetch origin` first to remove more). --dry-run writes
nothing, in the clone or its worktrees; git runs without optional locks, and fetches nothing for a partial
clone it finds. Sizes are disk usage, without what a
symlink points to; a file hard-linked from outside the worktree is counted although removing it frees nothing.

In the bwai sandbox (`gh-safe` on PATH) GitHub is read through `bwai-outside gh`. When GitHub or origin
cannot be read, nothing is removed. Exit status: 0; 1 when --remove kept a worktree or a removal failed;
2 when something could not be read.
"""

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

import available
import notify

ISSUE_NAME = re.compile(r"^issue-(\d+)(\D.*)?$")
REVIEW_NAME = re.compile(r"^review-(\d+)(\D.*)?$")
TIP = "review-tip"
TOOL_CHECKOUT = re.compile(r"^(branch|HEAD|[0-9a-f]{40})$")
REMOTE = "origin"
LIMIT = 100000
GIT_ENV_DROPPED = ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR", "GIT_OBJECT_DIRECTORY")


class ReadError(RuntimeError):
    pass


class Source:
    """The issues and pull requests of the repository."""

    def __init__(self, repo: str = available.REPO, runner=available.run, which=shutil.which):
        self.repo = repo
        self.runner = runner
        self.gh = available.Gh(repo, runner, which).gh

    def _list(self, noun: str, fields: str) -> list[dict]:
        found = json.loads(self.runner([*self.gh, noun, "-R", self.repo, "list", "--state", "all", "--limit",
                                        str(LIMIT), "--json", fields]))
        if len(found) >= LIMIT:
            raise ReadError(f"gh {noun} list returned {LIMIT} entries: the list may be cut short")
        return found

    def issues(self) -> dict[int, str]:
        return {i["number"]: i["state"].upper() for i in self._list("issue", "number,state")}

    def pulls(self) -> list[dict]:
        return self._list("pr", "number,state,headRefName,headRefOid")


def run_git(cwd, args, stdin=None, git_dir=None, work_tree=True) -> subprocess.CompletedProcess:
    env = {k: v for k, v in os.environ.items() if k not in GIT_ENV_DROPPED}
    env["GIT_OPTIONAL_LOCKS"] = "0"
    env["GIT_NO_LAZY_FETCH"] = "1"
    where = ["--git-dir", str(git_dir)] if git_dir else []
    if git_dir and work_tree:
        where += ["--work-tree", str(cwd)]
    return subprocess.run(["git", "--no-optional-locks", "-c", "core.fsmonitor=false", "-C", str(cwd), *where, *args],
                          input=stdin, capture_output=True, text=True, errors="surrogateescape", env=env)


def git(cwd, *args, stdin=None, git_dir=None, work_tree=True) -> str:
    done = run_git(cwd, args, stdin, git_dir, work_tree)
    if done.returncode:
        raise ReadError(f"git {' '.join(args[:3])} in {cwd}: {done.stderr.strip()}")
    return done.stdout


def real(path) -> str:
    return os.path.realpath(path)


def within(path: str, top: str) -> bool:
    return path == top or path.startswith(top + os.sep)


@dataclass
class Tree:
    path: str
    head: str = ""
    branch: str | None = None
    locked: str | None = None
    prunable: bool = False


def registered(root: str, **repository) -> list[Tree]:
    """A repository's worktrees, the main one first."""
    trees: list[Tree] = []
    for item in git(root, "worktree", "list", "--porcelain", "-z", **repository).split("\0"):
        key, _, value = item.partition(" ")
        if key == "worktree":
            trees.append(Tree(real(value)))
        elif key == "HEAD":
            trees[-1].head = value
        elif key == "branch":
            trees[-1].branch = value.removeprefix("refs/heads/")
        elif key == "locked":
            trees[-1].locked = value or "no reason given"
        elif key == "prunable":
            trees[-1].prunable = True
    return trees


def unit_of(path: str, root: str) -> str | None:
    """The nearest directory at or above `path`, inside the clone, that sits directly in a .worktrees directory."""
    p = Path(path)
    while str(p) != root and within(str(p), root):
        if p.parent.name == ".worktrees":
            return str(p)
        p = p.parent
    return None


def kind(name: str) -> tuple[str, int] | None:
    for what, pattern in (("issue", ISSUE_NAME), ("review", REVIEW_NAME)):
        m = pattern.match(name)
        if m:
            return what, int(m.group(1))
    return None


def tool_checkout(path: str) -> bool:
    p = Path(path)
    return bool(TOOL_CHECKOUT.match(p.name)) and p.parent.name == "reference" and p.parent.parent.name == "build"


class Published:
    """Which commits are safe elsewhere: on a branch of origin, or in a merged pull request's head."""

    def __init__(self, root: str, pulls: list[dict]):
        self.root = root
        heads = {}
        for line in git(root, "ls-remote", "--heads", REMOTE).splitlines():
            sha, ref = line.split("\t", 1)
            heads[ref.removeprefix("refs/heads/")] = sha
        fetched = set(self.present(set(heads.values())))
        self.unfetched = sorted(branch for branch, sha in heads.items() if sha not in fetched)
        self.tips = sorted(fetched | set(self.present(p["headRefOid"] for p in pulls if p["state"].upper() == "MERGED")))

    def present(self, shas) -> list[str]:
        wanted = sorted(set(shas))
        if not wanted:
            return []
        out = git(self.root, "cat-file", "--batch-check", stdin="".join(f"{s}\n" for s in wanted))
        return [line.split()[0] for line in out.splitlines() if line.split()[1:2] == ["commit"]]

    def missing(self, heads: list[str], extra=()) -> int:
        """How many commits of `heads` are in none of the published tips and none of `extra`."""
        excluded = self.tips + self.present(extra)
        revs = "".join([*(f"{h}\n" for h in heads), *(f"^{s}\n" for s in excluded)])
        return int(git(self.root, "rev-list", "--count", "--stdin", stdin=revs))


def hidden(path: str, **repository) -> list[str]:
    """The tracked files `git status` is told not to look at; a skipped file that is absent, as in a sparse
    checkout, holds nothing."""
    entries = git(path, "ls-files", "-v", "-z", **repository).split("\0")
    return [e[2:] for e in entries
            if e and (e[0].islower() or e[0] == "S" and os.path.lexists(os.path.join(path, e[2:])))]


def changes(path: str, **repository) -> tuple[list[str], list[str]]:
    """The changed tracked files and the untracked, unignored files of a working tree."""
    out = git(path, "status", "--porcelain", "-z", "--ignore-submodules=none", "--untracked-files=normal",
              **repository)
    tracked, other = [], []
    items = iter(out.split("\0"))
    for item in items:
        if not item:
            continue
        code, name = item[:2], item[3:]
        (other if code == "??" else tracked).append(name)
        if "R" in code or "C" in code:
            next(items, None)
    return tracked, other


def some(names: list[str]) -> str:
    return f"{len(names)}: {', '.join(names[:3])}{', ...' if len(names) > 3 else ''}"


def processes(proc: str = "/proc") -> list[tuple[int, str, str]] | None:
    """(pid, how, path) for every path a readable process holds, or None where there is no /proc."""
    if not os.path.isdir(os.path.join(proc, "self")):
        return None
    found = []
    for entry in os.listdir(proc):
        if not entry.isdigit():
            continue
        pid, base = int(entry), os.path.join(proc, entry)
        links = [("cwd", os.path.join(base, "cwd"))]
        if pid != os.getpid():
            links += [("program", os.path.join(base, "exe")), ("root", os.path.join(base, "root"))]
            try:
                links += [("open file", os.path.join(base, "fd", n)) for n in os.listdir(os.path.join(base, "fd"))]
            except OSError:
                pass
        for how, link in links:
            try:
                found.append((pid, how, os.readlink(link).removesuffix(" (deleted)")))
            except OSError:
                pass
        if pid == os.getpid():
            continue
        try:
            with open(os.path.join(base, "maps"), errors="surrogateescape") as f:
                mapped = {fields[5].rstrip("\n") for fields in (line.split(None, 5) for line in f) if len(fields) == 6}
            found += [(pid, "mapped file", m) for m in mapped if m.startswith("/")]
        except OSError:
            pass
        try:
            with open(os.path.join(base, "cmdline"), "rb") as f:
                args = os.fsdecode(f.read()).split("\0")
        except OSError:
            continue
        for arg in args:
            value = arg if arg.startswith("/") else arg.partition("=")[2]
            if value.startswith("/") and len(value) < 4096:
                found.append((pid, "argument", real(value)))
    return found


def survey(top: str, skipped: set[str], seen: set) -> tuple[int, list[str], list[str]]:
    """The disk usage of `top` without following links, and below it the directories that hold a .git entry
    and those that look like a bare repository."""
    size, repos, bare, todo = 0, [], [], [top]
    while todo:
        directory = todo.pop()
        found = {}
        try:
            with os.scandir(directory) as entries:
                for entry in entries:
                    info = entry.stat(follow_symlinks=False)
                    found[entry.name] = entry.is_dir()
                    if entry.name == ".git" and directory != top:
                        repos.append(directory)
                    if entry.is_dir(follow_symlinks=False):
                        if entry.path in skipped:
                            continue
                        todo.append(entry.path)
                    if (info.st_dev, info.st_ino) not in seen:
                        seen.add((info.st_dev, info.st_ino))
                        size += info.st_blocks * 512
        except OSError as e:
            raise ReadError(f"cannot read {directory}: {e.strerror}") from e
        if os.path.basename(directory) != ".git" and found.get("HEAD") is False and found.get("objects") \
                and found.get("refs"):
            bare.append(directory)
    return size, sorted(repos), sorted(bare)


def fetched(path: str, where: dict) -> list[str]:
    """The commits a shallow repository was cut off at: they came from its remote."""
    shallow = git(path, "rev-parse", "--path-format=absolute", "--git-path", "shallow", **where).strip()
    try:
        with open(shallow) as f:
            return f.read().split()
    except FileNotFoundError:
        return []


def foreign(path: str, top: str, bare: bool = False) -> list[str]:
    """What would be lost, on removing `top`, with a repository inside it that is not a worktree of this clone."""
    where = {"git_dir": path if bare else os.path.join(path, ".git"), "work_tree": not bare}
    reasons = []
    if not bare:
        tracked, untracked = changes(path, **where)
        if tracked or untracked:
            reasons.append(f"uncommitted changes ({some(tracked + untracked)})")
        unseen = hidden(path, **where)
        if unseen:
            reasons.append(f"files hidden from git status ({some(unseen)})")
    common = real(git(path, "rev-parse", "--path-format=absolute", "--git-common-dir", **where).strip())
    head = ["HEAD"] if run_git(path, ["rev-parse", "--verify", "-q", "HEAD"], **where).returncode == 0 else []
    if within(common, top):
        trees = registered(path, **where)
        heads = [t.head for t in trees if t.head.strip("0")]
        revs = ["--all", *head, *heads, "--not", "--remotes", *fetched(path, where)]
        if git(path, "for-each-ref", "--count=1", "refs/stash", **where).strip():
            reasons.append("a stash")
        outside = [t.path for t in trees[1:] if not within(t.path, top)]
        if outside:
            reasons.append(f"it has a worktree outside this one ({outside[0]})")
    else:
        revs = [*head, "--not", "--branches", "--remotes", "--tags"] if head else []
    count = int(git(path, "rev-list", "--count", *revs, **where)) if revs else 0
    if count:
        reasons.append(f"{count} unpushed commits")
    return reasons


def admin_directories(root: str) -> dict[str, str]:
    """Each linked worktree's path and the directory under .git/worktrees that registers it."""
    top = os.path.join(git(root, "rev-parse", "--path-format=absolute", "--git-common-dir").strip(), "worktrees")
    found = {}
    for name in os.listdir(top) if os.path.isdir(top) else []:
        admin = os.path.join(top, name)
        try:
            with open(os.path.join(admin, "gitdir"), errors="surrogateescape") as f:
                found[real(os.path.dirname(os.path.join(admin, f.read().strip())))] = admin
        except OSError:
            pass
    return found


def human(size: int) -> str:
    for unit, scale in (("GB", 1 << 30), ("MB", 1 << 20)):
        if size >= scale:
            return f"{size / scale:.1f} {unit}"
    return f"{size / 1024:.0f} KB"


def order(path: str):
    return -path.count(os.sep), [int(t) if t.isdigit() else t for t in re.split(r"(\d+)", path)]


class Sweep:
    def __init__(self, root, source, dry_run: bool, out=print, scan=processes):
        self.root = real(root)
        self.dry_run = dry_run
        self.out = out
        self.scan = scan
        self.issues = source.issues()
        self.pulls = source.pulls()
        self.by_number = {p["number"]: p for p in self.pulls}
        self.published = Published(self.root, self.pulls)
        self.trees = registered(self.root)[1:]
        self.admins = admin_directories(self.root)
        self.seen: set = set()
        self.gone: set[str] = set()
        self.removed = self.pruned = self.kept = self.total = self.failed = 0

    def shown(self, path: str) -> str:
        return os.path.relpath(path, self.root) if within(path, self.root) else path

    def keep(self, what: str, reasons: list[str]) -> None:
        self.kept += 1
        self.out(f"kept {what}: {'; '.join(reasons)}")

    def work_reasons(self, name: str, branch: str | None, head: str) -> list[str]:
        """Why the issue or pull request a directory is named after still needs it."""
        found = kind(name)
        if name == TIP:
            return ["review-tip stays"]
        if not found:
            return ["not an issue or review worktree"]
        what, n = found
        if what == "review":
            pull = self.by_number.get(n)
            if not pull:
                return [f"there is no pull request #{n}"]
            return [f"pull request #{n} is open"] if pull["state"].upper() == "OPEN" else []
        state = self.issues.get(n)
        if state is None:
            return [f"#{n} is not an issue"]
        reasons = [f"issue #{n} is open"] if state != "CLOSED" else []
        for pull in self.pulls:
            if pull["state"].upper() != "OPEN":
                continue
            m = ISSUE_NAME.match(pull["headRefName"])
            if (m and int(m.group(1)) == n) or pull["headRefName"] == branch or pull["headRefOid"] == head:
                reasons.append(f"pull request #{pull['number']} is open")
        return reasons

    def tree_reasons(self, tree: Tree, is_unit: bool) -> list[str]:
        reasons = []
        if tree.locked and not is_unit:
            reasons.append(f"locked ({tree.locked})")
        if is_unit or tree.branch is not None or not tool_checkout(tree.path):
            tracked, untracked = changes(tree.path)
            if tracked:
                reasons.append(f"uncommitted changes to tracked files ({some(tracked)})")
            if untracked:
                reasons.append(f"untracked files ({some(untracked)})")
            unseen = hidden(tree.path)
            if unseen:
                reasons.append(f"files hidden from git status ({some(unseen)})")
        found = kind(os.path.basename(tree.path)) if is_unit else None
        extra = [self.by_number[found[1]]["headRefOid"]] if found and found[0] == "review" else []
        own = git(tree.path, "for-each-ref", "--format=%(objectname)", "refs/worktree", "refs/bisect",
                  "refs/rewritten").split()
        count = self.published.missing([tree.head, *own], extra)
        if count:
            reasons.append(f"{count} commits on no branch of {REMOTE} and in no merged pull request (HEAD {tree.head[:9]})")
        return reasons

    def process_reasons(self, path: str) -> list[str]:
        found = self.scan()
        if found is None:
            return ["cannot look for running processes (no /proc)"]
        holders: dict[int, str] = {}
        for pid, how, held in found:
            if within(held, path):
                holders.setdefault(pid, how)
        if not holders:
            return []
        named = ", ".join(f"{pid} ({how})" for pid, how in sorted(holders.items())[:3])
        return [f"a running process is in it (pid {named})"]

    def judge(self, unit: Tree) -> tuple[list[str], int, list[Tree]]:
        """Why the unit is kept, and otherwise its size and the registered worktrees that go with it."""
        name = os.path.basename(unit.path)
        reasons = self.work_reasons(name, unit.branch, unit.head)
        if unit.locked:
            reasons.append(f"locked ({unit.locked})")
        if reasons:
            return reasons, 0, []
        inside = [t for t in self.trees
                  if t is not unit and not t.prunable and within(t.path, unit.path) and t.path not in self.gone]
        inner = [t for t in inside if unit_of(t.path, self.root) == unit.path]
        nested = sorted({unit_of(t.path, self.root) for t in inside} - {unit.path})
        reasons += [f"it holds the worktree {self.shown(p)}, which stays" for p in nested]
        reasons += self.tree_reasons(unit, True)
        for tree in inner:
            reasons += [f"{self.shown(tree.path)}: {r}" for r in self.tree_reasons(tree, False)]
        size = 0
        if not reasons:
            size, repos, bare = survey(unit.path, self.gone, self.seen)
            known = {t.path for t in self.trees if not t.prunable} | self.gone
            for repo, is_bare in [(r, False) for r in repos if r not in known] + [(r, True) for r in bare]:
                reasons += [f"{self.shown(repo)}: {r}" for r in foreign(repo, unit.path, is_bare)]
        reasons += self.process_reasons(unit.path)
        return reasons, size, inner

    def remove_registration(self, path: str) -> bool:
        done = run_git(self.root, ["worktree", "remove", "--force", path])
        if done.returncode:
            self.failed += 1
            self.out(f"FAILED to remove {self.shown(path)}: {done.stderr.strip()}")
        return not done.returncode

    def unit(self, tree: Tree) -> None:
        try:
            reasons, size, inner = self.judge(tree)
        except (ReadError, OSError) as e:
            reasons, size, inner = [f"cannot check it: {e}"], 0, []
        if reasons:
            self.keep(self.shown(tree.path), reasons)
            return
        if not self.dry_run:
            if not self.remove_registration(tree.path):
                return
            for t in sorted(inner, key=lambda t: order(t.path)):
                if not os.path.lexists(t.path):
                    self.remove_registration(t.path)
        self.gone |= {tree.path, *(t.path for t in inner)}
        self.removed += 1
        self.total += size
        self.out(f"{'would remove' if self.dry_run else 'removed'} {self.shown(tree.path)} ({human(size)})")

    def staged(self, tree: Tree) -> bool:
        """Whether the index of a registration whose directory is gone differs from its HEAD."""
        admin = self.admins.get(tree.path)
        if not admin:
            raise ReadError("its registration was not found under .git/worktrees")
        if not os.path.exists(os.path.join(admin, "index")):
            return False
        done = run_git(self.root, ["diff-index", "--cached", "--quiet", tree.head, "--"], git_dir=admin,
                       work_tree=False)
        if done.returncode not in (0, 1):
            raise ReadError(f"git diff-index: {done.stderr.strip()}")
        return done.returncode == 1

    def stale(self, tree: Tree) -> None:
        what = f"the registration {self.shown(tree.path)}"
        reasons = []
        if tree.locked:
            reasons.append(f"locked ({tree.locked})")
        if os.path.lexists(tree.path):
            reasons.append("its directory exists but git cannot read it")
        unit = unit_of(tree.path, self.root)
        if not within(tree.path, self.root):
            reasons.append("its directory is outside the clone and may only be out of sight here")
        elif tree.branch and not unit:
            reasons.append(f"it has the branch {tree.branch} checked out, outside .worktrees")
        if unit and kind(os.path.basename(unit)):
            at_unit = unit == tree.path
            reasons += self.work_reasons(os.path.basename(unit), tree.branch if at_unit else None,
                                         tree.head if at_unit else "")
        try:
            if self.staged(tree):
                reasons.append("it has staged changes")
            if tree.branch is None:
                refs = git(self.root, "for-each-ref", "--format=%(objectname)", "refs/heads", "refs/tags").split()
                if self.published.missing([tree.head], refs):
                    reasons.append(f"its detached HEAD {tree.head[:9]} is on no branch, tag or remote")
        except ReadError as e:
            reasons.append(f"cannot check it: {e}")
        if reasons:
            self.keep(what, reasons)
            return
        if not self.dry_run and not self.remove_registration(tree.path):
            return
        self.pruned += 1
        self.out(f"{'would prune' if self.dry_run else 'pruned'} {what} (its directory is gone)")

    def unregistered(self) -> list[str]:
        top = os.path.join(self.root, ".worktrees")
        if not os.path.isdir(top):
            return []
        known = {t.path for t in self.trees}
        with os.scandir(top) as entries:
            return sorted((e.path for e in entries if e.is_dir(follow_symlinks=False) and e.path not in known), key=order)

    def run(self, wanted: tuple[str, int] | None) -> None:
        """Remove what is done: every worktree, or only those of one issue or pull request."""
        def chosen(path: str) -> bool:
            if wanted is None:
                return True
            unit = unit_of(path, self.root)
            return bool(unit) and kind(os.path.basename(unit)) == wanted

        if self.published.unfetched:
            self.out(f"note: {len(self.published.unfetched)} branches of {REMOTE} have tips this clone has not fetched "
                     f"(git fetch {REMOTE}), so commits only they hold count as unpublished")
        present = sorted((t for t in self.trees if not t.prunable), key=lambda t: order(t.path))
        stale = sorted((t for t in self.trees if t.prunable), key=lambda t: order(t.path))
        for tree in present:
            unit = unit_of(tree.path, self.root)
            if not chosen(tree.path):
                continue
            if unit == tree.path:
                self.unit(tree)
            elif unit is None or unit not in {t.path for t in present}:
                self.keep(self.shown(tree.path), ["not an issue or review worktree"])
        for tree in stale:
            if chosen(tree.path):
                self.stale(tree)
        for path in self.unregistered():
            if chosen(path):
                self.keep(self.shown(path), ["not a registered worktree"])

    def summary(self) -> str:
        would = self.dry_run
        text = (f"{'Would remove' if would else 'Removed'} {self.removed} worktrees, {human(self.total)} in total; "
                f"{'would prune' if would else 'pruned'} {self.pruned} registrations; kept {self.kept}.")
        return text + (f" {self.failed} removals FAILED." if self.failed else "")


def number(text: str) -> int:
    return int(text.removeprefix("#"))


def main(argv=None, root=None, source=None, scan=processes) -> int:
    ap = argparse.ArgumentParser(prog="tools/worktree.sh", description=__doc__.split("\n", 1)[0], allow_abbrev=False)
    what = ap.add_mutually_exclusive_group(required=True)
    what.add_argument("--remove", nargs="?", const="", metavar="N", help="the worktrees of issue N, or with --pr")
    what.add_argument("--prune", action="store_true", help="every worktree whose work is done")
    ap.add_argument("--pr", type=number, metavar="PR", help="--remove: the review worktree of a pull request")
    ap.add_argument("--dry-run", action="store_true", help="list what would happen and change nothing")
    args = ap.parse_args(argv)
    wanted = None
    if args.prune:
        if args.pr is not None:
            ap.error("--pr goes with --remove")
    elif bool(args.remove) == (args.pr is not None):
        ap.error("--remove takes an issue number, or --pr <pull request number>")
    elif args.pr is not None:
        wanted = ("review", args.pr)
    else:
        if not args.remove.removeprefix("#").isdigit():
            ap.error(f"--remove: {args.remove!r} is not an issue number")
        wanted = ("issue", number(args.remove))
    try:
        sweep = Sweep(root or notify.clone_root(Path(__file__).resolve().parent), source or Source(), args.dry_run,
                      scan=scan)
        sweep.run(wanted)
    except (ReadError, available.GhError, OSError, ValueError, subprocess.CalledProcessError) as e:
        print(f"worktree_remove.py: {e}", file=sys.stderr)
        return 2
    if wanted and not (sweep.removed or sweep.pruned or sweep.kept or sweep.failed):
        print(f"no worktree of {'issue' if wanted[0] == 'issue' else 'pull request'} #{wanted[1]}")
    print(sweep.summary())
    return 1 if sweep.failed or (wanted and sweep.kept) else 0


if __name__ == "__main__":
    sys.exit(main())
