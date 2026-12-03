"""Tests for recordings.py: the manifest, the check, fetch from the cache, the release naming and push, against a fake store
behind a fake gh-release or a fake gh.

    python3 tools/test_recordings.py
"""

import hashlib
import io
import json
import os
import sys
import urllib.error
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import recordings


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


OLD = "recordings-ab"


def fake(test, target, name, side_effect):
    patch = mock.patch.object(target, name, side_effect=side_effect)
    patched = patch.start()
    test.addCleanup(patch.stop)
    return patched


def on_path(test, *commands):
    fake(test, recordings.shutil, "which", lambda command, *a, **k: f"/fake/{command}" if command in commands else None)


class Store:
    """The release store and the gh-release wrapper: append only, each asset named by the sha256 of its file."""

    def __init__(self, test, commands=("gh-release", "gh")):
        self.assets: set[tuple[str, str]] = set()
        self.calls: list[tuple[str, ...]] = []
        self.refuse = False
        self.asked = 0
        on_path(test, *commands)
        fake(test, recordings, "gh_release", self.gh_release)
        fake(test, recordings, "asset_exists", self.asset_exists)

    def asset_exists(self, digest, tag, repo):
        self.asked += 1
        return (digest, tag) in self.assets

    def gh_release(self, root, *args):
        self.calls.append(args)
        tag, files = args[3], [Path(f) for f in args[7:]]
        assert all(f.is_file() and not f.is_symlink() and f.is_relative_to(root / "build") for f in files)
        assert os.name == "nt" or all(f.parent.stat().st_mode & 0o777 == 0o755 and f.stat().st_mode & 0o777 == 0o644
                                      for f in files), "the broker's user cannot read the stage"
        names = [sha(f.read_bytes()) for f in files]
        if self.refuse or any((n, tag) in self.assets for n in names):
            return mock.Mock(returncode=1, stderr="refused", stdout="")
        self.assets.update((n, tag) for n in names)
        return mock.Mock(returncode=0, stderr="", stdout="")


def done(returncode=0, stdout="", stderr=""):
    return mock.Mock(returncode=returncode, stdout=stdout, stderr=stderr)


class Gh(Store):
    """A host without gh-release: the same store behind a fake gh that knows only how to view, create and add to a release."""

    def __init__(self, test):
        super().__init__(test, commands=("gh",))
        self.releases: dict[str, dict[str, tuple[int, str]]] = {}
        self.drafts: set[str] = set()
        self.commands: list[tuple[str, ...]] = []
        self.stop_after: int | None = None
        self.view_error = ""
        self.create_error = ""
        self.created_by_another = False
        fake(test, recordings, "gh", self.gh)

    def hold(self, tag, data, size=None, state="uploaded"):
        self.releases.setdefault(tag, {})[sha(data)] = (len(data) if size is None else size, state)
        self.assets.add((sha(data), tag))

    def verbs(self):
        return [command[1] for command in self.commands]

    def uploads(self):
        return [[Path(f).name for f in command[5:]] for command in self.commands if command[1] == "upload"]

    def gh(self, root, *args):
        self.commands.append(args)
        assert args[0] == "release" and args[3:5] == ("-R", "o/r"), args
        verb, tag, rest = args[1], args[2], args[5:]
        if verb == "view":
            assert rest == ("--json", "assets,isDraft"), args
            if self.view_error:
                return done(1, stderr=self.view_error)
            if tag not in self.releases:
                return done(1, stderr="release not found\n")
            assets = [{"name": name, "size": size, "state": state} for name, (size, state) in self.releases[tag].items()]
            return done(stdout=json.dumps({"assets": assets, "isDraft": tag in self.drafts}))
        if verb == "create":
            assert rest == ("--target", recordings.ANCHOR, "--title", tag, "--notes", "", "--latest=false"), args
            if self.created_by_another:
                self.releases[tag] = {}
            if self.create_error or tag in self.releases:
                return done(1, stderr=self.create_error or "a release with the same tag name already exists")
            self.releases[tag] = {}
            return done()
        assert verb == "upload", f"gh release {verb} does not only add"
        files = [root / f for f in rest]
        assert files and all(f.is_file() and not f.is_symlink() and f.is_relative_to(root / "build") for f in files), args
        assert [f.name for f in files] == [sha(f.read_bytes()) for f in files], args
        if self.refuse or any(f.name in self.releases[tag] for f in files):
            return done(1, stderr="asset under the same name already exists")
        stop, self.stop_after = self.stop_after, None
        for f in files[:stop]:
            self.hold(tag, f.read_bytes())
        return done() if stop is None else done(1, stderr="connection reset")


class Recordings(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / "repo"
        self.cache = Path(self.tmp.name) / "cache"
        env = mock.patch.dict("os.environ", {recordings.CACHE_ENV: str(self.cache)})
        env.start()
        self.addCleanup(env.stop)
        for name in ("gh_release", "gh"):
            fake(self, recordings, name, AssertionError(f"this test fakes no {name}"))
        (self.root / "reference").mkdir(parents=True)
        self.files = {"reference/presentation/a/presentation.bin.xz": b"one", "reference/presentation/a/scopes.txt.xz": b"two"}
        recordings.write_manifest([(sha(d), len(d), p, OLD) for p, d in self.files.items()], self.root)

    def place(self):
        for path, data in self.files.items():
            (self.root / path).parent.mkdir(parents=True, exist_ok=True)
            (self.root / path).write_bytes(data)

    def test_the_manifest_round_trips_sorted_by_path(self):
        entries = recordings.read_manifest(self.root)
        self.assertEqual([p for _, _, p, _ in entries], sorted(self.files))
        self.assertEqual(entries[0], (sha(b"one"), 3, "reference/presentation/a/presentation.bin.xz", OLD))

    def test_a_sha_that_is_not_hex_a_path_that_escapes_and_a_bad_tag_are_refused(self):
        good = sha(b"x")
        for line in (f"{'/' * 64}  1  reference/presentation/a/b  {OLD}", f"{'A' * 64}  1  reference/presentation/a/b  {OLD}",
                     f"{good}  1  reference/presentation/../../tools/x.py  {OLD}", f"{good}  1  reference/presentation/a/../b  {OLD}",
                     f"{good}  1  /reference/presentation/a/b  {OLD}", f"{good}  1  reference/presentation//a/b  {OLD}",
                     f"{good}  1  reference/presentation/a  {OLD}", f"{good}  1  reference/other/a/b  {OLD}",
                     f"{good}  1  reference/presentation/a/b", f"{good}  1  reference/presentation/a/b  v1.0",
                     f"{good}  1  reference/presentation/a/b c  {OLD}", f"{good}  1  reference/presentation/a/\x00b  {OLD}",
                     f"{good}  1  reference/presentation/a/b  recordings-../x"):
            with self.subTest(line=line), self.assertRaises(recordings.Error):
                recordings.parse_manifest(line + "\n")
        recordings.parse_manifest(f"{good}  1  reference/presentation/a/b  {OLD}\n")

    def test_a_malformed_line_is_refused(self):
        (self.root / recordings.MANIFEST).write_text("abc 1 reference/presentation/x\n")
        with self.assertRaises(recordings.Error):
            recordings.read_manifest(self.root)

    def test_a_missing_file_is_named_with_the_fetch_command(self):
        with self.assertRaises(recordings.Error) as raised:
            recordings.require(self.root)
        self.assertIn("presentation.bin.xz is missing", str(raised.exception))
        self.assertIn("recordings.py fetch", str(raised.exception))

    def test_a_file_with_another_hash_is_named(self):
        self.place()
        (self.root / "reference/presentation/a/scopes.txt.xz").write_bytes(b"TWO")
        self.assertEqual(recordings.problems(self.root), ["reference/presentation/a/scopes.txt.xz differs from reference/recordings.txt"])

    def test_matching_files_pass(self):
        self.place()
        recordings.require(self.root)

    def test_a_release_tag_comes_from_the_hashes_it_holds_whatever_their_order(self):
        one, two = sha(b"one"), sha(b"two")
        tag = recordings.release_tag([one, two])
        self.assertEqual(tag, recordings.release_tag([two, one, two]))
        self.assertRegex(tag, r"^recordings-[0-9a-f]{16}$")
        self.assertNotEqual(tag, recordings.release_tag([one]))
        self.assertTrue(recordings.asset_url(one, tag, "o/r").endswith(f"/o/r/releases/download/{tag}/{one}"))

    def test_fetch_downloads_once_from_each_lines_release_and_a_second_tree_downloads_nothing(self):
        asked = []

        def fake(digest, size, tag, dest, repo):
            asked.append(tag)
            dest.write_bytes({sha(d): d for d in self.files.values()}[digest])

        recordings.write_manifest([(sha(b"one"), 3, "reference/presentation/a/presentation.bin.xz", OLD),
                                   (sha(b"two"), 3, "reference/presentation/a/scopes.txt.xz", "recordings-0123456789abcdef")], self.root)
        with mock.patch.object(recordings, "download", side_effect=fake) as download:
            self.assertEqual(recordings.fetch(self.root, self.cache), (2, 2))
            recordings.require(self.root)
            other = Path(self.tmp.name) / "other"
            (other / "reference").mkdir(parents=True)
            (other / recordings.MANIFEST).write_text((self.root / recordings.MANIFEST).read_text())
            self.assertEqual(recordings.fetch(other, self.cache), (2, 0))
            recordings.require(other)
            self.assertEqual(download.call_count, 2)
        self.assertEqual(sorted(asked), ["recordings-0123456789abcdef", OLD])

    def fill_cache(self):
        self.cache.mkdir()
        for data in self.files.values():
            (self.cache / sha(data)).write_bytes(data)

    def test_fetch_keeps_an_unpushed_file_and_stops_naming_it(self):
        self.place()
        self.fill_cache()
        regenerated = self.root / "reference/presentation/a/scopes.txt.xz"
        regenerated.write_bytes(b"new")
        stray = self.root / "reference/presentation/gone/scopes.txt.xz"
        stray.parent.mkdir(parents=True)
        stray.write_bytes(b"x")
        with self.assertRaises(recordings.Error) as raised:
            recordings.fetch(self.root, self.cache)
        self.assertIn("recordings.py push", str(raised.exception))
        self.assertEqual((regenerated.read_bytes(), stray.read_bytes()), (b"new", b"x"))

    def test_fetch_replaces_a_file_an_earlier_fetch_left(self):
        self.place()
        self.fill_cache()
        old = b"an older recording"
        (self.cache / sha(old)).write_bytes(old)
        (self.root / "reference/presentation/a/scopes.txt.xz").write_bytes(old)
        stray = self.root / "reference/presentation/gone/scopes.txt.xz"
        stray.parent.mkdir(parents=True)
        stray.write_bytes(old)
        recordings.fetch(self.root, self.cache)
        recordings.require(self.root)
        self.assertFalse(stray.parent.exists())

    def test_fetch_force_discards_them_and_removes_the_emptied_directory(self):
        self.place()
        self.fill_cache()
        (self.root / "reference/presentation/a/scopes.txt.xz").write_bytes(b"new")
        stray = self.root / "reference/presentation/gone/scopes.txt.xz"
        stray.parent.mkdir(parents=True)
        stray.write_bytes(b"x")
        recordings.fetch(self.root, self.cache, force=True)
        self.assertFalse(stray.parent.exists())
        recordings.require(self.root)

    def test_a_download_that_fails_its_hash_is_refused(self):
        response = io.BytesIO(b"not the file")
        with mock.patch.object(recordings.urllib.request, "urlopen", side_effect=lambda *a, **k: io.BytesIO(b"not the file")):
            with self.assertRaises(recordings.Error) as raised:
                recordings.download(sha(b"one"), 3, OLD, self.cache / "x", "o/r")
        self.assertIn("cannot download", str(raised.exception))
        self.assertFalse((self.cache / "x").exists())

    def test_exist_names_an_asset_that_was_not_uploaded(self):
        error = urllib.error.HTTPError("u", 404, "Not Found", {}, None)
        with mock.patch.object(recordings.urllib.request, "urlopen", side_effect=error), \
                mock.patch.object(recordings, "tracked_recordings", return_value=[]):
            found = recordings.exist(self.root, "o/r")
        self.assertEqual(len(found), 2)
        self.assertIn(f"is not in release {OLD}", found[0])

    def test_exist_asks_for_each_asset_in_the_release_its_line_names(self):
        store = Store(self)
        store.assets = {(sha(b"one"), OLD), (sha(b"two"), "recordings-cd")}
        with mock.patch.object(recordings, "tracked_recordings", return_value=[]):
            found = recordings.exist(self.root, "o/r")
        self.assertEqual(len(found), 1)
        self.assertIn("scopes.txt.xz", found[0])

    def test_exist_names_a_tracked_recording(self):
        with mock.patch.object(recordings, "asset_exists", return_value=True), \
                mock.patch.object(recordings, "tracked_recordings", return_value=["reference/presentation/a/b"]):
            self.assertEqual(len(recordings.exist(self.root, "o/r")), 1)

    def regenerate(self, path="reference/presentation/a/scopes.txt.xz", data=b"new"):
        (self.root / path).parent.mkdir(parents=True, exist_ok=True)
        (self.root / path).write_bytes(data)

    def lines(self):
        return {path: (digest, tag) for digest, _, path, tag in recordings.read_manifest(self.root)}

    def test_push_uploads_only_what_changed_as_one_new_release_on_the_anchor(self):
        self.place()
        self.regenerate()
        self.regenerate("reference/presentation/b/scopes.txt.xz", b"newer")
        store = Store(self)
        tag = recordings.release_tag([sha(b"new"), sha(b"newer")])
        self.assertEqual(recordings.push(self.root, "o/r"), (3, 2, [tag]))
        self.assertEqual(len(store.calls), 1)
        self.assertEqual(store.calls[0][:7], ("-R", "o/r", "add", tag, "--by-hash", "--target", recordings.ANCHOR))
        self.assertEqual(store.assets, {(sha(b"new"), tag), (sha(b"newer"), tag)})
        self.assertEqual(store.asked, 0)
        self.assertEqual(self.lines(), {"reference/presentation/a/presentation.bin.xz": (sha(b"one"), OLD),
                                        "reference/presentation/a/scopes.txt.xz": (sha(b"new"), tag),
                                        "reference/presentation/b/scopes.txt.xz": (sha(b"newer"), tag)})
        self.assertTrue((self.cache / sha(b"new")).is_file())
        self.assertEqual(list((self.root / "build").iterdir()), [])

    def test_the_staged_files_are_readable_whatever_the_umask(self):
        self.place()
        self.regenerate()
        store = Store(self)
        old = os.umask(0o077)
        self.addCleanup(os.umask, old)
        self.assertEqual(recordings.push(self.root, "o/r")[1], 1)
        self.assertEqual(len(store.calls), 1)

    def test_push_refuses_a_path_the_manifest_cannot_name_before_it_uploads(self):
        self.place()
        self.regenerate()
        before = (self.root / recordings.MANIFEST).read_text()
        store = Store(self)
        for path in ("reference/presentation/a/scopes copy.xz", "reference/presentation/my scenario/scopes.txt.xz",
                     "reference/presentation/stray.xz", "reference/presentation/a/tab\there.xz",
                     "reference/presentation/a/line\nbreak.xz", "reference/presentation/a/no\u00a0break.xz",
                     "reference/presentation/a/back\\slash.xz"):
            if os.name == "nt" and (not path.isprintable() or "\\" in path):
                continue
            with self.subTest(path=path):
                self.regenerate(path, b"odd")
                with self.assertRaises(recordings.Error) as raised:
                    recordings.push(self.root, "o/r")
                self.assertIn("cannot name", str(raised.exception))
                (self.root / path).unlink()
        self.assertEqual((store.calls, store.asked), ([], 0))
        self.assertEqual((self.root / recordings.MANIFEST).read_text(), before)
        self.assertFalse((self.cache / sha(b"new")).exists())

    def test_push_with_nothing_changed_creates_nothing(self):
        self.place()
        store = Store(self)
        before = (self.root / recordings.MANIFEST).stat().st_mtime_ns
        self.assertEqual(recordings.push(self.root, "o/r"), (2, 0, []))
        self.assertEqual(store.calls, [])
        self.assertEqual((self.root / recordings.MANIFEST).stat().st_mtime_ns, before)

    def test_a_second_push_after_a_regeneration_creates_nothing(self):
        self.place()
        self.regenerate()
        store = Store(self)
        recordings.push(self.root, "o/r")
        self.assertEqual(recordings.push(self.root, "o/r"), (2, 0, []))
        self.assertEqual(len(store.calls), 1)

    def test_a_file_another_line_names_keeps_that_release_and_a_gone_file_loses_its_line(self):
        self.place()
        self.regenerate("reference/presentation/b/scopes.txt.xz", b"two")
        (self.root / "reference/presentation/a/scopes.txt.xz").unlink()
        store = Store(self)
        self.assertEqual(recordings.push(self.root, "o/r"), (2, 0, []))
        self.assertEqual(store.calls, [])
        self.assertEqual(self.lines()["reference/presentation/b/scopes.txt.xz"], (sha(b"two"), OLD))
        self.assertNotIn("reference/presentation/a/scopes.txt.xz", self.lines())

    def test_a_push_larger_than_a_release_makes_more_releases_in_calls_of_a_batch(self):
        self.place()
        for number in range(5):
            self.regenerate(f"reference/presentation/c{number}/scopes.txt.xz", b"%d" % number)
        store = Store(self)
        with mock.patch.object(recordings, "ASSETS_PER_RELEASE", 3), mock.patch.object(recordings, "FILES_PER_CALL", 2):
            total, uploaded, tags = recordings.push(self.root, "o/r")
        self.assertEqual((total, uploaded, len(set(tags))), (7, 5, 2))
        self.assertEqual([len(call[7:]) for call in store.calls], [2, 1, 2])

    def test_a_push_that_stopped_half_way_adds_only_the_rest_to_the_same_release(self):
        self.place()
        self.regenerate(data=b"new")
        self.regenerate("reference/presentation/b/scopes.txt.xz", b"newer")
        store = Store(self)
        tag = recordings.release_tag([sha(b"new"), sha(b"newer")])
        store.assets = {(sha(b"new"), tag)}
        self.assertEqual(recordings.push(self.root, "o/r"), (3, 1, [tag]))
        self.assertEqual([len(call[7:]) for call in store.calls], [2, 1])
        self.assertEqual(store.assets, {(sha(b"new"), tag), (sha(b"newer"), tag)})

    def test_a_refused_upload_leaves_the_manifest_and_the_cache(self):
        self.place()
        self.regenerate()
        before = (self.root / recordings.MANIFEST).read_text()
        store = Store(self)
        store.refuse = True
        with self.assertRaises(recordings.Error) as raised:
            recordings.push(self.root, "o/r")
        self.assertIn("gh-release add", str(raised.exception))
        self.assertEqual((self.root / recordings.MANIFEST).read_text(), before)
        self.assertFalse((self.cache / sha(b"new")).exists())

    def test_a_refused_upload_that_another_push_completed_is_a_success(self):
        self.place()
        self.regenerate()
        store = Store(self)

        def raced(root, *args):
            store.assets.add((sha(b"new"), args[3]))
            return mock.Mock(returncode=1, stderr="already exists", stdout="")

        with mock.patch.object(recordings, "gh_release", side_effect=raced):
            recordings.push(self.root, "o/r")
        self.assertEqual(self.lines()["reference/presentation/a/scopes.txt.xz"][0], sha(b"new"))

    def test_a_file_that_changes_while_staged_is_refused(self):
        self.place()
        self.regenerate()
        store = Store(self)
        real = recordings.shutil.copyfile

        def corrupt(src, dst):
            real(src, dst)
            Path(dst).write_bytes(b"changed")

        with mock.patch.object(recordings.shutil, "copyfile", side_effect=corrupt), self.assertRaises(recordings.Error):
            recordings.push(self.root, "o/r")
        self.assertEqual(store.calls, [])

    def two_changed(self):
        self.place()
        self.regenerate()
        self.regenerate("reference/presentation/b/scopes.txt.xz", b"newer")
        return recordings.release_tag([sha(b"new"), sha(b"newer")])

    def refused_push(self, *parts):
        before = (self.root / recordings.MANIFEST).read_text()
        with self.assertRaises(recordings.Error) as raised:
            recordings.push(self.root, "o/r")
        for part in parts:
            self.assertIn(part, str(raised.exception))
        self.assertEqual((self.root / recordings.MANIFEST).read_text(), before)
        self.assertFalse((self.cache / sha(b"new")).exists())

    def test_a_refusal_from_the_wrapper_never_falls_back_to_gh(self):
        self.two_changed()
        store = Store(self, commands=("gh-release", "gh"))
        store.refuse = True
        gh = fake(self, recordings, "gh", AssertionError("fell back to gh"))
        self.refused_push("gh-release add", "refused")
        self.assertEqual(len(store.calls), 1)
        gh.assert_not_called()

    def test_a_wrapper_that_cannot_run_never_falls_back_to_gh(self):
        self.two_changed()
        on_path(self, "gh-release", "gh")
        fake(self, recordings, "gh_release", lambda root, *args: recordings.run_uploader(root, "gh-release", args))
        gh = fake(self, recordings, "gh", AssertionError("fell back to gh"))
        with mock.patch.object(recordings.subprocess, "run", side_effect=FileNotFoundError):
            self.refused_push("cannot run gh-release")
        gh.assert_not_called()

    def test_without_gh_release_push_makes_the_release_on_the_anchor_and_uploads_with_gh(self):
        tag = self.two_changed()
        store = Gh(self)
        store.assets = {(sha(b"one"), OLD)}
        self.assertEqual(recordings.push(self.root, "o/r"), (3, 2, [tag]))
        self.assertEqual(store.verbs(), ["view", "create", "upload"])
        self.assertEqual(store.uploads(), [sorted([sha(b"new"), sha(b"newer")])])
        self.assertEqual(store.releases, {tag: {sha(b"new"): (3, "uploaded"), sha(b"newer"): (5, "uploaded")}})
        self.assertEqual((store.calls, store.asked), ([], 0))
        self.assertEqual(self.lines()["reference/presentation/b/scopes.txt.xz"], (sha(b"newer"), tag))
        self.assertTrue((self.cache / sha(b"new")).is_file())
        self.assertEqual(list((self.root / "build").iterdir()), [])
        with mock.patch.object(recordings, "tracked_recordings", return_value=[]):
            self.assertEqual(recordings.exist(self.root, "o/r"), [])

    def test_gh_adds_to_a_half_uploaded_release_only_what_it_lacks(self):
        tag = self.two_changed()
        store = Gh(self)
        store.hold(tag, b"new")
        self.assertEqual(recordings.push(self.root, "o/r"), (3, 1, [tag]))
        self.assertEqual(store.verbs(), ["view", "upload"])
        self.assertEqual(store.uploads(), [[sha(b"newer")]])

    def test_gh_adds_nothing_to_an_existing_release_that_holds_everything(self):
        tag = self.two_changed()
        store = Gh(self)
        store.hold(tag, b"new")
        store.hold(tag, b"newer")
        self.assertEqual(recordings.push(self.root, "o/r"), (3, 0, [tag]))
        self.assertEqual(store.verbs(), ["view"])
        self.assertEqual(self.lines()["reference/presentation/a/scopes.txt.xz"], (sha(b"new"), tag))

    def test_gh_stops_at_an_asset_with_another_size_or_unfinished_before_it_uploads(self):
        tag = self.two_changed()
        store = Gh(self)
        for size, state in ((4, "uploaded"), (3, "starter")):
            with self.subTest(size=size, state=state):
                store.commands.clear()
                store.hold(tag, b"new", size, state)
                self.refused_push(sha(b"new"), f"size {size}", state, "never replaces or deletes")
                self.assertEqual(store.verbs(), ["view"])
                self.assertEqual(store.releases, {tag: {sha(b"new"): (size, state)}})

    def test_gh_stops_at_a_draft_release(self):
        tag = self.two_changed()
        store = Gh(self)
        store.releases[tag] = {}
        store.drafts.add(tag)
        self.refused_push("is a draft")
        self.assertEqual(store.verbs(), ["view"])

    def test_a_view_that_fails_otherwise_than_not_found_creates_nothing(self):
        self.two_changed()
        store = Gh(self)
        store.view_error = "HTTP 401: Bad credentials"
        self.refused_push("gh release view", "Bad credentials")
        self.assertEqual(store.verbs(), ["view"])

    def test_gh_uses_a_release_another_push_made_first(self):
        tag = self.two_changed()
        store = Gh(self)
        store.created_by_another = True
        self.assertEqual(recordings.push(self.root, "o/r"), (3, 2, [tag]))
        self.assertEqual(store.verbs(), ["view", "create", "view", "upload"])

    def test_a_release_gh_cannot_create_is_an_error(self):
        self.two_changed()
        store = Gh(self)
        store.create_error = "HTTP 403: Resource not accessible"
        self.refused_push("gh release create", "Resource not accessible")
        self.assertEqual(store.verbs(), ["view", "create", "view"])

    def test_a_gh_upload_that_stops_half_way_is_repeated_with_the_rest(self):
        tag = self.two_changed()
        store = Gh(self)
        store.stop_after = 1
        self.assertEqual(recordings.push(self.root, "o/r"), (3, 2, [tag]))
        self.assertEqual(store.verbs(), ["view", "create", "upload", "view", "upload"])
        self.assertEqual([len(names) for names in store.uploads()], [2, 1])
        self.assertEqual(set(store.releases[tag]), {sha(b"new"), sha(b"newer")})

    def test_a_gh_upload_that_adds_nothing_is_an_error(self):
        self.two_changed()
        store = Gh(self)
        store.refuse = True
        self.refused_push("gh release upload", "already exists")
        self.assertEqual(store.verbs(), ["view", "create", "upload", "view"])

    def test_gh_uploads_in_the_same_releases_and_batches_as_the_wrapper(self):
        self.place()
        for number in range(5):
            self.regenerate(f"reference/presentation/c{number}/scopes.txt.xz", b"%d" % number)
        store = Gh(self)
        with mock.patch.object(recordings, "ASSETS_PER_RELEASE", 3), mock.patch.object(recordings, "FILES_PER_CALL", 2):
            total, uploaded, tags = recordings.push(self.root, "o/r")
        shas = sorted(sha(b"%d" % number) for number in range(5))
        self.assertEqual((total, uploaded, tags), (7, 5, [recordings.release_tag(shas[:3]), recordings.release_tag(shas[3:])]))
        self.assertEqual([len(names) for names in store.uploads()], [2, 1, 2])
        self.assertEqual(store.verbs().count("create"), 2)

    def test_push_with_neither_command_names_both(self):
        self.two_changed()
        on_path(self)
        self.refused_push("neither gh-release nor gh is on PATH")

    def test_push_with_nothing_changed_needs_neither_command(self):
        self.place()
        on_path(self)
        self.assertEqual(recordings.push(self.root, "o/r"), (2, 0, []))

    def test_push_says_which_command_it_uploaded_with(self):
        for commands, said in ((("gh-release", "gh"), "through gh-release"), (("gh",), "with gh, as gh-release is not on PATH")):
            with self.subTest(said=said):
                on_path(self, *commands)
                with mock.patch.object(recordings, "read_manifest", side_effect=[[], [("s", 1, "p", OLD)], [("s", 1, "p", OLD)]]), \
                        mock.patch.object(recordings, "push", return_value=(1, 1, ["recordings-ab"])), \
                        mock.patch.object(sys, "argv", ["recordings.py", "push"]), \
                        mock.patch.object(sys, "stdout", new_callable=io.StringIO) as out:
                    self.assertEqual(recordings.main(), 0)
                self.assertIn(f"1 uploaded to recordings-ab {said}", out.getvalue())

    def test_the_anchor_is_a_commit(self):
        self.assertRegex(recordings.ANCHOR, r"^[0-9a-f]{40}$")


if __name__ == "__main__":
    unittest.main()
