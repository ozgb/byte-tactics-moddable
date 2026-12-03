"""Tests for worktree_remove.py and worktree.sh, on throwaway repositories and a canned GitHub, with no network.

    uv run tools/test_worktree_remove.py
"""

import contextlib
import hashlib
import io
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
import unittest.mock
from pathlib import Path

import worktree_remove

TOOLS = Path(__file__).resolve().parent


class Fake:
    """Canned GitHub: issue states and pull requests."""

    def __init__(self):
        self.states: dict[int, str] = {}
        self.prs: list[dict] = []

    def issues(self):
        return dict(self.states)

    def pulls(self):
        return list(self.prs)

    def pull(self, number, state, head, branch):
        self.prs.append({"number": number, "state": state, "headRefOid": head, "headRefName": branch})


class Case(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(os.path.realpath(tmp.name))
        env = {
            "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1", "GIT_CEILING_DIRECTORIES": str(self.tmp),
            "GIT_AUTHOR_NAME": "Test", "GIT_AUTHOR_EMAIL": "test@example.invalid",
            "GIT_COMMITTER_NAME": "Test", "GIT_COMMITTER_EMAIL": "test@example.invalid",
        }
        patch = unittest.mock.patch.dict(os.environ, env)
        patch.start()
        self.addCleanup(patch.stop)
        for name in worktree_remove.GIT_ENV_DROPPED:
            os.environ.pop(name, None)
        self.origin = self.tmp / "origin.git"
        self.root = self.tmp / "clone"
        self.git(self.tmp, "init", "-q", "--bare", "-b", "moddable", str(self.origin))
        self.git(self.tmp, "init", "-q", "-b", "moddable", str(self.root))
        self.write(self.root / ".gitignore", "/build/\n/toolchain\n/orig/\n/.worktrees/\n")
        self.write(self.root / "tracked.txt", "one\n")
        self.git(self.root, "add", "-A")
        self.git(self.root, "commit", "-qm", "first")
        self.git(self.root, "remote", "add", "origin", str(self.origin))
        self.git(self.root, "push", "-q", "origin", "moddable")
        self.git(self.root, "fetch", "-q", "origin")
        self.write(self.root / "toolchain" / "cl.exe", "compiler\n")
        self.write(self.root / "orig" / "TotalA.exe", "game\n")
        self.github = Fake()

    def git(self, cwd, *args) -> str:
        return subprocess.run(["git", "-C", str(cwd), *args], check=True, capture_output=True, text=True).stdout.strip()

    def write(self, path: Path, text: str) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    def worktree(self, name: str, issue: int | None = None, state: str = "CLOSED", under: Path | None = None) -> Path:
        path = (under or self.root) / ".worktrees" / name
        self.git(self.root, "worktree", "add", "-q", "-b", name, str(path), "moddable")
        (path / "toolchain").symlink_to(self.root / "toolchain")
        (path / "orig").mkdir()
        (path / "orig" / "TotalA.exe").symlink_to(self.root / "orig" / "TotalA.exe")
        if issue is not None:
            self.github.states[issue] = state
        return path

    def commit(self, path: Path, name: str = "work.txt") -> str:
        self.write(path / name, "work\n")
        self.git(path, "add", name)
        self.git(path, "commit", "-qm", f"add {name} in {path.relative_to(self.tmp)}")
        return self.git(path, "rev-parse", "HEAD")

    def run_tool(self, *argv, scan=worktree_remove.processes) -> tuple[int, str]:
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = worktree_remove.main(list(argv), root=self.root, source=self.github, scan=scan)
        return code, out.getvalue() + err.getvalue()

    def prune(self, *argv) -> str:
        code, out = self.run_tool("--prune", *argv)
        self.assertEqual(code, 0, out)
        return out

    def kept(self, out: str, path: Path, reason: str) -> None:
        shown = os.path.relpath(path, self.root)
        lines = [line for line in out.splitlines() if line.startswith(f"kept {shown}: ")]
        self.assertEqual(len(lines), 1, out)
        self.assertIn(reason, lines[0])
        self.assertTrue(path.is_dir(), out)

    def removed(self, out: str, path: Path) -> None:
        self.assertIn(f"removed {os.path.relpath(path, self.root)} (", out)
        self.assertFalse(os.path.lexists(path), out)
        self.assertNotIn(str(path) + "\n", self.git(self.root, "worktree", "list", "--porcelain") + "\n")


class Removal(Case):
    def test_a_done_worktree_goes_and_link_targets_stay(self):
        path = self.worktree("issue-5", 5)
        outside = self.tmp / "pt5"
        self.write(outside / "prefix" / "save.txt", "keep me\n")
        (path / "build").mkdir()
        (path / "build" / "playtest").symlink_to(outside)
        (path / "build" / "drive").mkdir()
        (path / "build" / "drive" / "z:").symlink_to(self.tmp)
        (path / "build" / "source").symlink_to(self.root / "tracked.txt")
        self.write(path / "build" / "output.bin", "x" * 3_000_000)
        out = self.prune()
        self.removed(out, path)
        self.assertRegex(out, r"removed \.worktrees/issue-5 \(\d\.\d MB\)")
        self.assertRegex(out, r"Removed 1 worktrees, \d\.\d MB in total; pruned 0 registrations; kept 0\.")
        self.assertEqual((self.root / "toolchain" / "cl.exe").read_text(), "compiler\n")
        self.assertEqual((self.root / "orig" / "TotalA.exe").read_text(), "game\n")
        self.assertEqual((outside / "prefix" / "save.txt").read_text(), "keep me\n")
        self.assertEqual((self.root / "tracked.txt").read_text(), "one\n")
        self.assertTrue(self.git(self.root, "rev-parse", "issue-5"))

    def test_uncommitted_changes_keep(self):
        edited = self.worktree("issue-5", 5)
        self.write(edited / "tracked.txt", "two\n")
        staged = self.worktree("issue-6", 6)
        self.write(staged / "new.txt", "new\n")
        self.git(staged, "add", "new.txt")
        deleted = self.worktree("issue-7", 7)
        (deleted / "tracked.txt").unlink()
        out = self.prune()
        for path in (edited, staged, deleted):
            self.kept(out, path, "uncommitted changes to tracked files")

    def test_untracked_files_keep_and_ignored_ones_do_not(self):
        stray = self.worktree("issue-5", 5)
        self.write(stray / "notes.diff", "unsaved\n")
        built = self.worktree("issue-6", 6)
        self.write(built / "build" / "scratch" / "log.txt", "output\n")
        out = self.prune()
        self.kept(out, stray, "untracked files (1: notes.diff)")
        self.removed(out, built)

    def test_unpublished_commits_keep(self):
        path = self.worktree("issue-5", 5)
        self.commit(path)
        self.kept(self.prune(), path, "1 commits on no branch of origin and in no merged pull request")

    def test_a_stale_tracking_ref_is_not_the_remote(self):
        path = self.worktree("issue-5", 5)
        self.commit(path)
        self.git(path, "push", "-q", "origin", "issue-5")
        self.git(self.origin, "update-ref", "-d", "refs/heads/issue-5")
        self.assertTrue(self.git(self.root, "rev-parse", "origin/issue-5"))
        self.kept(self.prune(), path, "1 commits on no branch of origin")

    def test_a_rewound_branch_of_origin_vouches_for_nothing(self):
        path = self.worktree("issue-5", 5)
        self.commit(path)
        self.git(path, "push", "-q", "origin", "issue-5")
        self.git(self.origin, "update-ref", "refs/heads/issue-5", "refs/heads/moddable")
        self.kept(self.prune(), path, "1 commits on no branch of origin")

    def test_an_unfetched_tip_is_said_and_vouches_for_nothing(self):
        path = self.worktree("issue-5", 5)
        self.commit(path)
        self.git(path, "push", "-q", "origin", "issue-5")
        other = self.tmp / "other"
        self.git(self.tmp, "clone", "-q", "-b", "issue-5", str(self.origin), str(other))
        self.commit(other, "theirs.txt")
        self.git(other, "push", "-q", "origin", "issue-5")
        out = self.prune()
        self.assertIn("note: 1 branches of origin have tips this clone has not fetched", out)
        self.kept(out, path, "1 commits on no branch of origin")
        self.git(self.root, "fetch", "-q", "origin")
        out = self.prune()
        self.assertNotIn("note:", out)
        self.removed(out, path)

    def test_files_hidden_from_status_keep(self):
        assumed = self.worktree("issue-5", 5)
        self.git(assumed, "update-index", "--assume-unchanged", "tracked.txt")
        skipped = self.worktree("issue-6", 6)
        self.git(skipped, "update-index", "--skip-worktree", "tracked.txt")
        self.write(skipped / "tracked.txt", "local only\n")
        out = self.prune()
        for path in (assumed, skipped):
            self.kept(out, path, "files hidden from git status (1: tracked.txt)")

    def test_a_file_left_out_of_a_sparse_checkout_does_not_keep(self):
        path = self.worktree("issue-5", 5)
        self.git(path, "update-index", "--skip-worktree", "tracked.txt")
        (path / "tracked.txt").unlink()
        self.removed(self.prune(), path)

    def test_a_ref_of_the_worktree_alone_keeps(self):
        path = self.worktree("issue-5", 5)
        base = self.git(path, "rev-parse", "HEAD")
        self.commit(path)
        self.git(path, "update-ref", "refs/worktree/wip", "HEAD")
        self.git(path, "reset", "-q", "--hard", base)
        self.kept(self.prune(), path, "1 commits on no branch of origin")

    def test_a_review_of_no_pull_request_keeps(self):
        path = self.worktree("review-77")
        self.kept(self.prune(), path, "there is no pull request #77")

    def test_an_open_pull_request_at_the_same_head_keeps(self):
        path = self.worktree("issue-5", 5)
        head = self.commit(path)
        self.git(path, "push", "-q", "origin", "issue-5")
        self.github.pull(90, "OPEN", head, "someone-elses-branch")
        self.kept(self.prune(), path, "pull request #90 is open")

    def test_a_directory_git_cannot_read_keeps_its_registration(self):
        path = self.worktree("issue-5", 5)
        (path / ".git").unlink()
        out = self.prune()
        self.assertIn("kept the registration .worktrees/issue-5: its directory exists but git cannot read it", out)
        self.assertTrue((path / "tracked.txt").exists())
        self.assertIn(str(path), self.git(self.root, "worktree", "list", "--porcelain"))

    def test_pushed_commits_may_go(self):
        path = self.worktree("issue-5", 5)
        self.commit(path)
        self.git(path, "push", "-q", "origin", "issue-5")
        self.removed(self.prune(), path)

    def test_a_squash_merge_counts_when_the_head_is_the_merged_head(self):
        merged = self.worktree("issue-5", 5)
        self.github.pull(50, "MERGED", self.commit(merged), "issue-5")
        moved_on = self.worktree("issue-6", 6)
        self.github.pull(60, "MERGED", self.commit(moved_on), "issue-6")
        self.commit(moved_on, "more.txt")
        behind = self.worktree("issue-7", 7)
        first = self.commit(behind)
        self.github.pull(70, "MERGED", self.commit(behind, "more.txt"), "issue-7")
        self.git(behind, "reset", "-q", "--hard", first)
        closed = self.worktree("issue-8", 8)
        self.github.pull(80, "CLOSED", self.commit(closed), "issue-8")
        out = self.prune()
        self.removed(out, merged)
        self.removed(out, behind)
        self.kept(out, moved_on, "1 commits on no branch")
        self.kept(out, closed, "1 commits on no branch")

    def test_an_open_issue_keeps_every_worktree_of_it(self):
        plain = self.worktree("issue-5", 5, "OPEN")
        other = self.worktree("issue-5-reference")
        lettered = self.worktree("issue-5b")
        out = self.prune()
        for path in (plain, other, lettered):
            self.kept(out, path, "issue #5 is open")

    def test_an_open_pull_request_keeps_a_closed_issue(self):
        by_name = self.worktree("issue-5", 5)
        self.github.pull(50, "OPEN", "0" * 40, "issue-5-reference")
        by_branch = self.worktree("issue-6-pages", 6)
        self.github.pull(60, "OPEN", "0" * 40, "issue-6-pages")
        neighbour = self.worktree("issue-55", 55)
        out = self.prune()
        self.kept(out, by_name, "pull request #50 is open")
        self.kept(out, by_branch, "pull request #60 is open")
        self.removed(out, neighbour)

    def test_names_that_say_nothing_keep(self):
        unknown = self.worktree("issue-5")
        helper = self.worktree("kit-1426")
        tip = self.worktree("review-tip")
        unregistered = self.root / ".worktrees" / "issue-9"
        unregistered.mkdir()
        self.github.states[9] = "CLOSED"
        locked = self.worktree("issue-6", 6)
        self.git(self.root, "worktree", "lock", "--reason", "mine", str(locked))
        out = self.prune()
        self.kept(out, unknown, "#5 is not an issue")
        self.kept(out, helper, "not an issue or review worktree")
        self.kept(out, tip, "review-tip stays")
        self.kept(out, unregistered, "not a registered worktree")
        self.kept(out, locked, "locked (mine)")

    def test_a_running_process_keeps(self):
        if worktree_remove.processes() is None:
            self.skipTest("no /proc")
        cwd = self.worktree("issue-5", 5)
        opened = self.worktree("issue-6", 6)
        self.write(opened / "build" / "log.txt", "")
        argument = self.worktree("issue-7", 7)
        sleep = [sys.executable, "-c", "import sys, time; print(flush=True); time.sleep(120)"]
        holders = [subprocess.Popen(sleep, cwd=cwd, stdout=subprocess.PIPE),
                   subprocess.Popen([sys.executable, "-c",
                                     "import sys, time; f = open(sys.argv[1] + '/log.txt'); print(flush=True); "
                                     "time.sleep(120)", str(opened / "build")], cwd=self.tmp, stdout=subprocess.PIPE),
                   subprocess.Popen([*sleep, f"--build-dir={argument}/build"], cwd=self.tmp, stdout=subprocess.PIPE)]
        try:
            for p in holders:
                p.stdout.readline()
            out = self.prune()
            for path, p in zip((cwd, opened, argument), holders):
                self.kept(out, path, f"a running process is in it (pid {p.pid}")
        finally:
            for p in holders:
                p.terminate()
                p.wait()
                p.stdout.close()
        out = self.prune()
        for path in (cwd, opened, argument):
            self.removed(out, path)

    def test_nothing_goes_when_processes_cannot_be_seen(self):
        path = self.worktree("issue-5", 5)
        code, out = self.run_tool("--prune", scan=lambda: None)
        self.assertEqual(code, 0, out)
        self.kept(out, path, "cannot look for running processes")


class Nested(Case):
    def checkout(self, unit: Path, name: str, rev: str = "moddable") -> Path:
        path = unit / "build" / "reference" / name
        self.git(self.root, "worktree", "add", "-q", "--detach", str(path), rev)
        return path

    def test_a_tool_checkout_goes_with_its_worktree_changes_and_all(self):
        unit = self.worktree("issue-5", 5)
        inner = self.checkout(unit, "branch")
        self.write(inner / "tracked.txt", "copied by the tool\n")
        self.write(inner / "commit.txt", "output\n")
        deeper = self.checkout(inner, "HEAD")
        out = self.prune()
        self.removed(out, unit)
        listing = self.git(self.root, "worktree", "list", "--porcelain")
        self.assertNotIn(str(inner), listing)
        self.assertNotIn(str(deeper), listing)

    def test_untracked_files_in_a_worktree_inside_keep(self):
        detached = self.worktree("issue-5", 5)
        first = detached / "build" / "scratch" / "wt"
        self.git(self.root, "worktree", "add", "-q", "--detach", str(first), "moddable")
        by_hand = self.worktree("issue-6", 6)
        second = self.checkout(by_hand, "by-hand")
        branched = self.worktree("issue-7", 7)
        third = branched / "build" / "scratch" / "wt"
        self.git(self.root, "worktree", "add", "-q", "-b", "helper", str(third), "moddable")
        named_like_the_tool = self.worktree("issue-8", 8)
        fourth = named_like_the_tool / "build" / "reference" / "branch"
        self.git(self.root, "worktree", "add", "-q", "-b", "mine", str(fourth), "moddable")
        for inner in (first, second, third, fourth):
            self.write(inner / "src" / "new_module.cpp", "never added\n")
        out = self.prune()
        for unit in (detached, by_hand, branched, named_like_the_tool):
            self.kept(out, unit, "untracked files (1: src/)")
        for inner in (first, second, third, fourth):
            self.assertTrue((inner / "src" / "new_module.cpp").exists())

    def test_a_locked_worktree_inside_keeps(self):
        unit = self.worktree("issue-5", 5)
        inner = self.checkout(unit, "branch")
        self.git(self.root, "worktree", "lock", "--reason", "in use", str(inner))
        self.kept(self.prune(), unit, ".worktrees/issue-5/build/reference/branch: locked (in use)")

    def test_a_checkout_with_commits_of_its_own_keeps(self):
        unit = self.worktree("issue-5", 5)
        inner = self.checkout(unit, "branch")
        self.commit(inner)
        self.kept(self.prune(), unit, ".worktrees/issue-5/build/reference/branch: 1 commits on no branch")

    def test_another_worktree_under_build_is_not_a_tool_checkout(self):
        unit = self.worktree("issue-5", 5)
        inner = self.checkout(unit, "by-hand")
        self.write(inner / "tracked.txt", "edited by hand\n")
        self.kept(self.prune(), unit, "build/reference/by-hand: uncommitted changes to tracked files")

    def test_a_worktree_nested_in_dot_worktrees_is_judged_alone(self):
        outer = self.worktree("issue-5", 5)
        inner = self.worktree("issue-6", 6, "OPEN", under=outer)
        out = self.prune()
        self.kept(out, inner, "issue #6 is open")
        self.kept(out, outer, "it holds the worktree .worktrees/issue-5/.worktrees/issue-6, which stays")
        self.github.states[6] = "CLOSED"
        out = self.prune()
        self.removed(out, inner)
        self.removed(out, outer)

    def test_a_done_worktree_inside_a_kept_one_goes(self):
        outer = self.worktree("issue-lead-messages")
        inner = self.worktree("issue-6", 6, under=outer)
        out = self.prune()
        self.removed(out, inner)
        self.kept(out, outer, "not an issue or review worktree")

    def test_a_nested_clone_with_unpushed_work_keeps(self):
        pushed = self.worktree("issue-5", 5)
        unpushed = self.worktree("issue-6", 6)
        edited = self.worktree("issue-7", 7)
        drafted = self.worktree("issue-8", 8)
        for path in (pushed, unpushed, edited, drafted):
            self.git(self.tmp, "clone", "-q", str(self.origin), str(path / "build" / "scratch" / "other"))
        self.commit(unpushed / "build" / "scratch" / "other")
        self.write(edited / "build" / "scratch" / "other" / "tracked.txt", "changed\n")
        self.write(drafted / "build" / "scratch" / "other" / "draft.md", "never added\n")
        out = self.prune()
        self.removed(out, pushed)
        self.kept(out, unpushed, "build/scratch/other: 1 unpushed commits")
        self.kept(out, edited, "build/scratch/other: uncommitted changes")
        self.kept(out, drafted, "build/scratch/other: uncommitted changes (1: draft.md)")

    def clone(self, issue: int, *flags) -> tuple[Path, Path]:
        unit = self.worktree(f"issue-{issue}", issue)
        path = unit / "build" / "scratch" / "other"
        self.git(self.tmp, "clone", "-q", *flags, str(self.origin), str(path))
        return unit, path

    def test_a_commit_only_a_local_tag_holds_keeps(self):
        unit, path = self.clone(5)
        self.commit(path)
        self.git(path, "tag", "wip")
        self.git(path, "reset", "-q", "--hard", "origin/moddable")
        self.kept(self.prune(), unit, "build/scratch/other: 1 unpushed commits")

    def test_a_commit_only_a_custom_ref_holds_keeps(self):
        unit, path = self.clone(5)
        self.commit(path)
        self.git(path, "update-ref", "refs/wip/x", "HEAD")
        self.git(path, "reset", "-q", "--hard", "origin/moddable")
        self.kept(self.prune(), unit, "build/scratch/other: 1 unpushed commits")

    def test_a_commit_in_a_worktree_of_the_clone_elsewhere_keeps(self):
        unit, path = self.clone(5)
        elsewhere = self.tmp / "elsewhere"
        self.git(path, "worktree", "add", "-q", "--detach", str(elsewhere))
        out = self.prune()
        self.kept(out, unit, f"build/scratch/other: it has a worktree outside this one ({elsewhere})")
        self.commit(elsewhere)
        self.kept(self.prune(), unit, "build/scratch/other: 1 unpushed commits")
        shutil.rmtree(elsewhere)
        self.kept(self.prune(), unit, "build/scratch/other: 1 unpushed commits")

    def runtime_clone(self) -> tuple[Path, Path]:
        self.git(self.origin, "tag", "v1", "moddable")
        unit = self.worktree("issue-5", 5)
        path = unit / "build" / "compiler-rt"
        self.git(self.tmp, "clone", "-q", "-c", "advice.detachedHead=false", "--depth", "1", "--branch", "v1",
                 f"file://{self.origin}", str(path))
        self.assertTrue((path / ".git" / "shallow").is_file())
        self.assertEqual(self.git(path, "branch", "-r"), "")
        return unit, path

    def test_an_untouched_shallow_tag_clone_goes_with_its_worktree(self):
        unit, path = self.runtime_clone()
        self.removed(self.prune(), unit)

    def test_a_commit_on_a_shallow_tag_clone_keeps(self):
        unit, path = self.runtime_clone()
        self.commit(path)
        self.kept(self.prune(), unit, "build/compiler-rt: 1 unpushed commits")

    def test_a_branch_a_local_tag_or_a_custom_ref_on_a_shallow_clone_keeps(self):
        unit, path = self.runtime_clone()
        self.git(path, "switch", "-q", "-c", "mine")
        self.commit(path)
        self.git(path, "tag", "wip")
        self.git(path, "update-ref", "refs/wip/x", "HEAD")
        self.git(path, "switch", "-q", "--detach", "v1")
        self.git(path, "branch", "-q", "-D", "mine")
        self.kept(self.prune(), unit, "build/compiler-rt: 1 unpushed commits")
        self.git(path, "tag", "-d", "wip")
        self.kept(self.prune(), unit, "build/compiler-rt: 1 unpushed commits")
        self.git(path, "update-ref", "-d", "refs/wip/x")
        self.removed(self.prune(), unit)

    def test_a_branch_on_a_shallow_clone_keeps(self):
        unit, path = self.runtime_clone()
        self.git(path, "switch", "-q", "-c", "mine")
        self.commit(path)
        self.git(path, "switch", "-q", "--detach", "v1")
        self.kept(self.prune(), unit, "build/compiler-rt: 1 unpushed commits")

    def test_an_edit_or_a_stash_in_a_shallow_clone_keeps(self):
        unit, path = self.runtime_clone()
        self.write(path / "scratch.txt", "x\n")
        self.kept(self.prune(), unit, "build/compiler-rt: uncommitted changes")
        (path / "scratch.txt").unlink()
        self.write(path / "tracked.txt", "put aside\n")
        self.git(path, "stash", "push", "-q")
        self.kept(self.prune(), unit, "build/compiler-rt: a stash")

    def test_a_worktree_of_the_clone_inside_goes_with_it(self):
        unit, path = self.clone(5)
        self.git(path, "worktree", "add", "-q", "--detach", str(unit / "build" / "scratch" / "second"))
        self.removed(self.prune(), unit)

    def test_a_stash_in_a_nested_clone_keeps(self):
        unit, path = self.clone(5)
        self.write(path / "tracked.txt", "put aside\n")
        self.git(path, "stash", "push", "-q")
        self.kept(self.prune(), unit, "build/scratch/other: a stash")

    def test_a_tag_on_a_remote_branch_does_not_keep(self):
        unit, path = self.clone(5)
        self.git(path, "tag", "release")
        self.removed(self.prune(), unit)

    def test_a_bare_repository_with_commits_of_its_own_keeps(self):
        unit = self.worktree("issue-5", 5)
        bare = unit / "build" / "scratch" / "backup.git"
        self.git(self.tmp, "init", "-q", "--bare", str(bare))
        author = self.worktree("author")
        self.commit(author)
        self.git(author, "push", "-q", str(bare), "author")
        empty = self.worktree("issue-6", 6)
        self.git(self.tmp, "init", "-q", "--bare", str(empty / "build" / "empty.git"))
        out = self.prune()
        self.kept(out, unit, "build/scratch/backup.git: 2 unpushed commits")
        self.removed(out, empty)

    def test_a_worktree_of_another_repository(self):
        other = self.tmp / "other"
        self.git(self.tmp, "clone", "-q", str(self.origin), str(other))
        safe = self.worktree("issue-5", 5)
        self.git(other, "worktree", "add", "-q", "-b", "side", str(safe / "build" / "wt"))
        self.commit(safe / "build" / "wt")
        lost = self.worktree("issue-6", 6)
        self.git(other, "worktree", "add", "-q", "--detach", str(lost / "build" / "wt"))
        self.commit(lost / "build" / "wt")
        out = self.prune()
        self.removed(out, safe)
        self.kept(out, lost, "build/wt: 1 unpushed commits")

    def test_a_broken_nested_repository_keeps(self):
        path = self.worktree("issue-5", 5)
        self.write(path / "build" / "scratch" / "lost" / ".git", "gitdir: /nowhere\n")
        self.kept(self.prune(), path, "cannot check it")


class Stale(Case):
    def gone(self, path: Path) -> None:
        shutil.rmtree(path)

    def registrations(self) -> str:
        return self.git(self.root, "worktree", "list", "--porcelain")

    def test_registrations_of_missing_directories(self):
        done = self.worktree("issue-5", 5)
        self.commit(done)
        still_open = self.worktree("issue-6", 6, "OPEN")
        lost = self.root / ".worktrees" / "issue-7" / "build" / "reference" / "HEAD"
        self.git(self.root, "worktree", "add", "-q", "--detach", str(lost), "moddable")
        self.commit(lost)
        safe = self.root / "build" / "reference" / "branch"
        self.git(self.root, "worktree", "add", "-q", "--detach", str(safe), "moddable")
        self.github.states[7] = "CLOSED"
        for path in (done, still_open, lost, safe):
            self.gone(path)
        out = self.prune()
        self.assertIn("pruned the registration .worktrees/issue-5 (its directory is gone)", out)
        self.assertIn("pruned the registration build/reference/branch (its directory is gone)", out)
        self.assertIn("kept the registration .worktrees/issue-6: issue #6 is open", out)
        self.assertRegex(out, r"kept the registration \.worktrees/issue-7/build/reference/HEAD: its detached HEAD \w{9} is")
        listing = self.registrations()
        self.assertNotIn(f"{done}\n", listing)
        self.assertNotIn(str(safe), listing)
        self.assertIn(str(still_open), listing)
        self.assertIn(str(lost), listing)

    def test_registrations_that_hold_something_or_may_be_out_of_sight_stay(self):
        staged = self.worktree("issue-5", 5)
        self.write(staged / "new.txt", "staged only\n")
        self.git(staged, "add", "new.txt")
        branched = self.root / "build" / "side"
        self.git(self.root, "worktree", "add", "-q", "-b", "side", str(branched), "moddable")
        outside = self.tmp / "elsewhere"
        self.git(self.root, "worktree", "add", "-q", "--detach", str(outside), "moddable")
        for path in (staged, branched, outside):
            self.gone(path)
        out = self.prune()
        self.assertIn("kept the registration .worktrees/issue-5: it has staged changes", out)
        self.assertIn("kept the registration build/side: it has the branch side checked out, outside .worktrees", out)
        self.assertIn(f"kept the registration {outside}: its directory is outside the clone", out)
        listing = self.registrations()
        for path in (staged, branched, outside):
            self.assertIn(str(path), listing)


class Modes(Case):
    def snapshot(self) -> dict:
        found = {}
        for directory, names, files in os.walk(self.tmp):
            for name in [*names, *files]:
                path = os.path.join(directory, name)
                info = os.lstat(path)
                content = ""
                if stat.S_ISLNK(info.st_mode):
                    content = os.readlink(path)
                elif stat.S_ISREG(info.st_mode):
                    content = hashlib.sha256(Path(path).read_bytes()).hexdigest()
                found[path] = (info.st_mode, info.st_mtime_ns, content)
        return found

    def test_dry_run_writes_nothing_and_lists_what_prune_then_does(self):
        done = self.worktree("issue-5", 5)
        os.utime(done / "tracked.txt", ns=(1, 1))
        inner = done / "build" / "reference" / "branch"
        self.git(self.root, "worktree", "add", "-q", "--detach", str(inner), "moddable")
        os.utime(inner / "tracked.txt", ns=(1, 1))
        nested = self.worktree("issue-6", 6, under=done)
        open_one = self.worktree("issue-7", 7, "OPEN")
        missing = self.worktree("issue-8", 8)
        shutil.rmtree(missing)
        self.git(self.tmp, "clone", "-q", str(self.origin), str(done / "build" / "scratch" / "other"))
        other = self.tmp / "other"
        self.git(self.tmp, "clone", "-q", str(self.origin), str(other))
        self.commit(other)
        self.git(other, "push", "-q", "origin", "moddable:elsewhere")
        before = self.snapshot()
        dry = self.prune("--dry-run")
        self.assertEqual(self.snapshot(), before)
        self.assertIn("note: 1 branches of origin have tips this clone has not fetched", dry)
        self.assertIn("would remove .worktrees/issue-5 (", dry)
        self.assertIn("would remove .worktrees/issue-5/.worktrees/issue-6 (", dry)
        self.assertIn("would prune the registration .worktrees/issue-8", dry)
        self.assertRegex(dry, r"Would remove 2 worktrees, .* in total; would prune 1 registrations; kept 1\.")
        real = self.prune()
        self.assertEqual(real, dry.replace("would remove", "removed").replace("would prune", "pruned")
                         .replace("Would remove", "Removed"))
        self.assertTrue(open_one.is_dir())
        self.assertFalse(done.exists())
        self.assertFalse(nested.exists())

    def test_remove_one_issue(self):
        first = self.worktree("issue-5", 5)
        second = self.worktree("issue-5-reference")
        other = self.worktree("issue-6", 6)
        missing = self.worktree("issue-7", 7)
        shutil.rmtree(missing)
        code, out = self.run_tool("--remove", "#5")
        self.assertEqual(code, 0, out)
        self.removed(out, first)
        self.removed(out, second)
        self.assertTrue(other.is_dir())
        self.assertIn(str(missing), self.git(self.root, "worktree", "list", "--porcelain"))
        self.assertNotIn("issue-6", out)
        code, out = self.run_tool("--remove", "99")
        self.assertEqual(code, 0, out)
        self.assertIn("no worktree of issue #99", out)

    def test_remove_says_when_it_keeps(self):
        path = self.worktree("issue-5", 5, "OPEN")
        code, out = self.run_tool("--remove", "5")
        self.assertEqual(code, 1, out)
        self.kept(out, path, "issue #5 is open")

    def test_remove_a_review_worktree(self):
        author = self.worktree("author")
        head = self.commit(author)
        review = self.root / ".worktrees" / "review-48"
        self.git(self.root, "worktree", "add", "-q", "--detach", str(review), head)
        same_number = self.worktree("issue-48", 48)
        self.github.pull(48, "OPEN", head, "author")
        code, out = self.run_tool("--remove", "--pr", "48")
        self.assertEqual(code, 1, out)
        self.kept(out, review, "pull request #48 is open")
        self.github.prs[0]["state"] = "CLOSED"
        self.git(review, "commit", "-q", "--allow-empty", "-m", "test merge")
        code, out = self.run_tool("--remove", "--pr", "48")
        self.assertEqual(code, 1, out)
        self.kept(out, review, "1 commits on no branch")
        self.git(review, "checkout", "-q", "--detach", head)
        code, out = self.run_tool("--remove", "--pr", "48")
        self.assertEqual(code, 0, out)
        self.removed(out, review)
        self.assertTrue(same_number.is_dir())

    def test_bad_arguments(self):
        for argv in ((), ("--remove",), ("--remove", "x"), ("--remove", "5", "--pr", "6"), ("--prune", "--pr", "6"),
                     ("--dry-run",)):
            with self.subTest(argv=argv), self.assertRaises(SystemExit):
                self.run_tool(*argv)

    def test_nothing_goes_when_github_cannot_be_read(self):
        path = self.worktree("issue-5", 5)

        def fail():
            raise worktree_remove.available.GhError("no network")

        self.github.pulls = fail
        code, out = self.run_tool("--prune")
        self.assertEqual(code, 2, out)
        self.assertTrue(path.is_dir())

    def test_nothing_goes_when_origin_cannot_be_read(self):
        path = self.worktree("issue-5", 5)
        self.git(self.root, "remote", "set-url", "origin", str(self.tmp / "absent.git"))
        code, out = self.run_tool("--prune")
        self.assertEqual(code, 2, out)
        self.assertTrue(path.is_dir())


class GitHub(unittest.TestCase):
    def test_reads_every_issue_and_pull_request(self):
        calls = []

        def runner(argv):
            calls.append(argv)
            if "issue" in argv:
                return json.dumps([{"number": 5, "state": "CLOSED"}])
            return json.dumps([])

        source = worktree_remove.Source("o/r", runner, lambda name: f"/bin/{name}")
        self.assertEqual(source.issues(), {5: "CLOSED"})
        self.assertEqual(source.pulls(), [])
        self.assertEqual(calls[0][:6], ["bwai-outside", "gh", "issue", "-R", "o/r", "list"])
        self.assertIn("all", calls[1])

    def test_a_list_cut_short_is_refused(self):
        source = worktree_remove.Source("o/r", lambda argv: json.dumps([{}] * worktree_remove.LIMIT), lambda name: None)
        with self.assertRaises(worktree_remove.ReadError):
            source.pulls()


class Script(Case):
    """tools/worktree.sh in a throwaway clone, with stand-ins for uv and gh."""

    def setUp(self):
        super().setUp()
        for name in ("worktree.sh", "worktree_remove.py", "available.py", "notify.py"):
            self.write(self.root / "tools" / name, (TOOLS / name).read_text())
        (self.root / "tools" / "worktree.sh").chmod(0o755)
        self.write(self.root / "tools" / "recordings.py", "")
        self.git(self.root, "add", "-A")
        self.git(self.root, "commit", "-qm", "tools")
        self.git(self.root, "push", "-q", "origin", "moddable")
        fake = self.tmp / "bin"
        self.write(fake / "uv", f"""#!/bin/sh
shift
while [ "${{1#--}}" != "$1" ]; do shift; done
[ "$1" = python ] && shift
exec "{sys.executable}" "$@"
""")
        self.write(fake / "gh", f"""#!/bin/sh
case "$1" in
    issue) echo '[{{"number": 5, "state": "CLOSED"}}]' ;;
    *) echo '[]' ;;
esac
""")
        for name in ("uv", "gh"):
            (fake / name).chmod(0o755)
        self.env = {**os.environ, "PATH": f"{fake}:/usr/bin:/bin"}

    def script(self, cwd: Path, *args) -> subprocess.CompletedProcess:
        return subprocess.run([str(cwd / "tools" / "worktree.sh"), *args], cwd=self.tmp, env=self.env,
                              capture_output=True, text=True)

    def test_creates_under_the_main_root_and_removes(self):
        first = self.script(self.root, "5")
        self.assertEqual(first.returncode, 0, first.stderr)
        path = self.root / ".worktrees" / "issue-5"
        self.assertEqual(first.stdout.strip(), str(path))
        second = self.script(path, "6")
        self.assertEqual(second.returncode, 0, second.stderr)
        self.assertEqual(second.stdout.strip(), str(self.root / ".worktrees" / "issue-6"))
        dry = self.script(path, "--prune", "--dry-run")
        self.assertEqual(dry.returncode, 0, dry.stderr)
        self.assertIn("would remove .worktrees/issue-5 (", dry.stdout)
        self.assertIn("kept .worktrees/issue-6: #6 is not an issue", dry.stdout)
        done = self.script(self.root, "--remove", "5")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertFalse(path.exists())
        self.assertEqual((self.root / "toolchain" / "cl.exe").read_text(), "compiler\n")

    def test_a_mistyped_option_creates_nothing(self):
        done = self.script(self.root, "--prnue")
        self.assertEqual(done.returncode, 1)
        self.assertIn("usage:", done.stderr)
        self.assertFalse((self.root / ".worktrees").exists())


if __name__ == "__main__":
    unittest.main()
