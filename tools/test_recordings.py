"""Tests for recordings.py: the manifest, the check, fetch from the cache and the release naming.

    python3 tools/test_recordings.py
"""

import hashlib
import io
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


class Recordings(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / "repo"
        self.cache = Path(self.tmp.name) / "cache"
        env = mock.patch.dict("os.environ", {recordings.CACHE_ENV: str(self.cache)})
        env.start()
        self.addCleanup(env.stop)
        (self.root / "reference").mkdir(parents=True)
        self.files = {"reference/presentation/a/presentation.bin.xz": b"one", "reference/presentation/a/scopes.txt.xz": b"two"}
        recordings.write_manifest([(sha(d), len(d), p) for p, d in self.files.items()], self.root)

    def place(self):
        for path, data in self.files.items():
            (self.root / path).parent.mkdir(parents=True, exist_ok=True)
            (self.root / path).write_bytes(data)

    def test_the_manifest_round_trips_sorted_by_path(self):
        entries = recordings.read_manifest(self.root)
        self.assertEqual([p for _, _, p in entries], sorted(self.files))
        self.assertEqual(entries[0], (sha(b"one"), 3, "reference/presentation/a/presentation.bin.xz"))

    def test_a_sha_that_is_not_hex_and_a_path_that_escapes_are_refused(self):
        good = sha(b"x")
        for line in (f"{'/' * 64}  1  reference/presentation/a/b", f"{'A' * 64}  1  reference/presentation/a/b",
                     f"{good}  1  reference/presentation/../../tools/x.py", f"{good}  1  reference/presentation/a/../b",
                     f"{good}  1  /reference/presentation/a/b", f"{good}  1  reference/presentation//a/b",
                     f"{good}  1  reference/presentation/a", f"{good}  1  reference/other/a/b"):
            with self.subTest(line=line), self.assertRaises(recordings.Error):
                recordings.parse_manifest(line + "\n")
        recordings.parse_manifest(f"{good}  1  reference/presentation/a/b\n")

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

    def test_the_asset_is_named_by_its_hash_in_the_release_of_its_first_byte(self):
        digest = sha(b"one")
        self.assertEqual(recordings.release_tag(digest), "recordings-" + digest[:2])
        self.assertTrue(recordings.asset_url(digest, "o/r").endswith(f"/o/r/releases/download/recordings-{digest[:2]}/{digest}"))

    def test_fetch_downloads_once_and_a_second_tree_downloads_nothing(self):
        def fake(digest, size, dest, repo):
            dest.write_bytes({sha(d): d for d in self.files.values()}[digest])

        with mock.patch.object(recordings, "download", side_effect=fake) as download:
            self.assertEqual(recordings.fetch(self.root, self.cache), (2, 2))
            recordings.require(self.root)
            other = Path(self.tmp.name) / "other"
            (other / "reference").mkdir(parents=True)
            (other / recordings.MANIFEST).write_text((self.root / recordings.MANIFEST).read_text())
            self.assertEqual(recordings.fetch(other, self.cache), (2, 0))
            recordings.require(other)
            self.assertEqual(download.call_count, 2)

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
                recordings.download(sha(b"one"), 3, self.cache / "x", "o/r")
        self.assertIn("cannot download", str(raised.exception))
        self.assertFalse((self.cache / "x").exists())

    def test_exist_names_an_asset_that_was_not_uploaded(self):
        error = urllib.error.HTTPError("u", 404, "Not Found", {}, None)
        with mock.patch.object(recordings.urllib.request, "urlopen", side_effect=error), \
                mock.patch.object(recordings, "tracked_recordings", return_value=[]):
            found = recordings.exist(self.root, "o/r")
        self.assertEqual(len(found), 2)
        self.assertIn("is not in release", found[0])

    def test_exist_names_a_tracked_recording(self):
        with mock.patch.object(recordings, "asset_exists", return_value=True), \
                mock.patch.object(recordings, "tracked_recordings", return_value=["reference/presentation/a/b"]):
            self.assertEqual(len(recordings.exist(self.root, "o/r")), 1)

    def test_push_uploads_only_what_the_release_lacks_and_writes_the_manifest(self):
        self.place()
        have = {recordings.release_tag(sha(b"one")): {sha(b"one")}}
        calls = []

        def fake_gh(*args):
            calls.append(args)
            return mock.Mock(returncode=0, stderr="", stdout="")

        with mock.patch.object(recordings, "release_assets", side_effect=lambda tag, repo: have.get(tag, set())), \
                mock.patch.object(recordings, "gh", side_effect=fake_gh):
            total, uploaded = recordings.push(self.root, "o/r")
        self.assertEqual((total, uploaded), (2, 1))
        self.assertEqual([c[:2] for c in calls], [("release", "upload")])
        self.assertNotIn("--clobber", calls[0])
        self.assertEqual(len(recordings.read_manifest(self.root)), 2)
        self.assertTrue((self.cache / sha(b"two")).is_file())

    def test_a_failed_upload_that_another_push_completed_is_a_success(self):
        self.place()
        seen = iter([set(), {sha(b"one"), sha(b"two")}])
        failing = mock.Mock(returncode=1, stderr="already exists", stdout="")
        with mock.patch.object(recordings, "release_assets", side_effect=lambda tag, repo: next(seen, {sha(b"one"), sha(b"two")})), \
                mock.patch.object(recordings, "gh", return_value=failing):
            recordings.push(self.root, "o/r")

    def test_a_file_that_changes_while_staged_is_refused(self):
        self.place()
        real = recordings.shutil.copyfile

        def corrupt(src, dst):
            real(src, dst)
            Path(dst).write_bytes(b"changed")

        with mock.patch.object(recordings, "release_assets", return_value=set()), \
                mock.patch.object(recordings.shutil, "copyfile", side_effect=corrupt), \
                mock.patch.object(recordings, "gh", return_value=mock.Mock(returncode=0, stderr="", stdout="")):
            with self.assertRaises(recordings.Error):
                recordings.push(self.root, "o/r")


if __name__ == "__main__":
    unittest.main()
