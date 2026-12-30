"""Tests for the clean-room proxy and canary manifest, on localhost and temp trees only.

    python3 tools/test_cleanroom.py
    uv run tools/test_cleanroom.py
"""

import asyncio
import contextlib
import fcntl
import http.server
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import threading
import unittest
from unittest import mock
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "cleanroom"))

import broker as bk
import canary as cn
import coresandbox as cs
import headbuild as hb
import launch as ln
import manifest as mf
import proxy as px

import oraclegate as og
import presentationgate as pg


class AllowlistTests(unittest.TestCase):
    def test_comments_blanks_and_default_port(self):
        got = px.parse_allowlist("# c\n\n  api.example.com  \nother.example:8443\n")
        self.assertEqual(got, {("api.example.com", 443), ("other.example", 8443)})

    def test_case_is_folded(self):
        self.assertEqual(px.parse_allowlist("API.Example.COM\n"), {("api.example.com", 443)})
        self.assertEqual(px.split_target("Api.Example.Com:443"), ("api.example.com", 443))

    def test_exact_match_only(self):
        allowed = px.parse_allowlist("api.anthropic.com\n")
        for target in (
            "evil.api.anthropic.com.attacker.net:443",
            "evil.api.anthropic.com:443",
            "anthropic.com:443",
            "api.anthropic.com:80",
        ):
            self.assertNotIn(px.split_target(target), allowed)
        self.assertIn(px.split_target("API.anthropic.com:443"), allowed)

    def test_ip_literals_refused_unless_listed(self):
        allowed = px.parse_allowlist("api.example.com\n10.0.0.5:8080\n")
        self.assertNotIn(px.split_target("10.0.0.5:443"), allowed)
        self.assertNotIn(px.split_target("127.0.0.1:443"), allowed)
        self.assertIn(px.split_target("10.0.0.5:8080"), allowed)

    def test_malformed_targets(self):
        for bad in ("", "host:", "host:abc", "host:0", "host:70000", ":80", "a:b:c", "[::1"):
            self.assertIsNone(px.split_target(bad), bad)
        self.assertEqual(px.split_target("[::1]:80"), ("::1", 80))
        with self.assertRaises(ValueError):
            px.parse_allowlist("host:abc\n")


class ProxyTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.log = self.dir / "proxy.log"
        self.addCleanup(self.tmp.cleanup)

    async def exchange(self, port, payload, expect_echo=None):
        reader, writer = await asyncio.open_connection("127.0.0.1", port)
        writer.write(payload)
        await writer.drain()
        head = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), 5)
        echoed = None
        if expect_echo is not None:
            writer.write(expect_echo)
            await writer.drain()
            echoed = await asyncio.wait_for(reader.readexactly(len(expect_echo)), 5)
        writer.close()
        await writer.wait_closed()
        return head.split(b"\r\n", 1)[0].decode(), echoed

    async def scenario(self):
        async def echo(reader, writer):
            while data := await reader.read(1024):
                writer.write(data)
                await writer.drain()
            writer.close()

        echo_server = await asyncio.start_server(echo, "127.0.0.1", 0)
        echo_port = echo_server.sockets[0].getsockname()[1]
        allowed = {("127.0.0.1", echo_port)}
        server, proxy = await px.start(allowed, self.log, "127.0.0.1", 0)
        port = server.sockets[0].getsockname()[1]
        results = {}
        results["ok"] = await self.exchange(
            port, f"CONNECT 127.0.0.1:{echo_port} HTTP/1.1\r\nHost: x\r\n\r\n".encode(), b"hello"
        )
        results["port"] = await self.exchange(port, f"CONNECT 127.0.0.1:{echo_port + 1} HTTP/1.1\r\n\r\n".encode())
        results["get"] = await self.exchange(port, b"GET http://127.0.0.1/ HTTP/1.1\r\nHost: 127.0.0.1\r\n\r\n")
        results["garbage"] = await self.exchange(port, b"garbage\r\n\r\n")
        results["bad_target"] = await self.exchange(port, b"CONNECT nonsense: HTTP/1.1\r\n\r\n")
        await asyncio.sleep(0.2)
        server.close()
        echo_server.close()
        proxy.log.close()
        return echo_port, results

    def test_end_to_end(self):
        echo_port, results = asyncio.run(self.scenario())
        self.assertEqual(results["ok"], ("HTTP/1.1 200 Connection established", b"hello"))
        self.assertTrue(results["port"][0].startswith("HTTP/1.1 403"))
        self.assertTrue(results["get"][0].startswith("HTTP/1.1 403"))
        self.assertTrue(results["garbage"][0].startswith("HTTP/1.1 400"))
        self.assertTrue(results["bad_target"][0].startswith("HTTP/1.1 400"))
        records = [json.loads(line) for line in self.log.read_text().splitlines()]
        requests = [r for r in records if r.get("event") != "close"]
        closes = [r for r in records if r.get("event") == "close"]
        self.assertEqual(len(requests), 5)
        by_target = {r["target"]: r for r in requests}
        ok = by_target[f"127.0.0.1:{echo_port}"]
        self.assertTrue(ok["allowed"])
        self.assertEqual(ok["status"], 200)
        self.assertEqual(ok["method"], "CONNECT")
        self.assertFalse(by_target[f"127.0.0.1:{echo_port + 1}"]["allowed"])
        self.assertEqual(by_target["http://127.0.0.1/"]["status"], 403)
        self.assertEqual(len([r for r in requests if r["status"] == 400]), 2)
        self.assertEqual(len(closes), 1)
        self.assertEqual(closes[0]["bytes_up"], 5)
        self.assertEqual(closes[0]["bytes_down"], 5)

    def check(self, log_lines, allow_text):
        log = self.dir / "c.log"
        allow = self.dir / "allow.txt"
        log.write_text("".join(json.dumps(r) + "\n" for r in log_lines))
        allow.write_text(allow_text)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = px.main(["--check-log", str(log), "--allow", str(allow)])
        return code, out.getvalue()

    def test_check_log(self):
        good = {"method": "CONNECT", "target": "a.example:443", "allowed": True, "status": 200}
        close = {"event": "close", "target": "a.example:443"}
        code, out = self.check([good, close], "a.example\n")
        self.assertEqual(code, 0)
        self.assertIn("proxy log: 1 requests, all on the allowlist", out)
        refused = {"method": "CONNECT", "target": "b.example:443", "allowed": False, "status": 403}
        code, out = self.check([good, refused], "a.example\n")
        self.assertEqual(code, 1)
        self.assertIn("b.example:443", out)
        plain = {"method": "GET", "target": "http://a.example/", "allowed": False, "status": 403}
        code, _ = self.check([plain], "a.example\n")
        self.assertEqual(code, 1)


class ManifestTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / "repo"
        (self.root / "src").mkdir(parents=True)
        (self.root / "include").mkdir()
        (self.root / "src" / "a.cpp").write_text("int a;\n")
        (self.root / "include" / "b.h").write_text("int b;\n")
        (self.root / "other.txt").write_text("not listed\n")
        self.manifest = Path(self.tmp.name) / "manifest.txt"

    def run_tool(self, *argv):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = mf.main(list(argv))
        return code, out.getvalue()

    def build(self):
        code, _ = self.run_tool("build", str(self.root), "--out", str(self.manifest))
        self.assertEqual(code, 0)

    def test_build_lists_src_and_include_sorted(self):
        self.build()
        lines = [x for x in self.manifest.read_text().splitlines() if x.endswith(("src/a.cpp", "include/b.h"))]
        self.assertEqual(len(lines), 2)
        self.assertEqual(lines, sorted(lines))
        self.assertTrue(any(line.endswith("  src/a.cpp") for line in lines))
        self.assertFalse(any("other.txt" in line for line in lines))

    def test_extra_files(self):
        extra = Path(self.tmp.name) / "x.bin"
        extra.write_bytes(b"extra")
        self.build()
        before = len(self.manifest.read_text().splitlines())
        self.run_tool("build", str(self.root), "--out", str(self.manifest), "--extra", str(extra))
        self.assertEqual(len(self.manifest.read_text().splitlines()), before + 1)

    def test_scan_finds_copy_and_rename(self):
        self.build()
        scanned = Path(self.tmp.name) / "scanned"
        scanned.mkdir()
        (scanned / "copy.cpp").write_text("int a;\n")
        (scanned / "renamed.dat").write_text("int a;\n")
        (scanned / "different.cpp").write_text("int c;\n")
        code, out = self.run_tool("scan", str(self.manifest), str(scanned))
        self.assertEqual(code, 1)
        self.assertIn("copy.cpp", out)
        self.assertIn("renamed.dat", out)
        self.assertNotIn("different.cpp", out)

    def test_scan_clean(self):
        self.build()
        scanned = Path(self.tmp.name) / "scanned"
        scanned.mkdir()
        (scanned / "different.cpp").write_text("int c;\n")
        code, out = self.run_tool("scan", str(self.manifest), str(scanned))
        self.assertEqual(code, 0)
        self.assertIn("canary: 1 files scanned, no file of the manifest", out)

    def test_size_cap(self):
        self.build()
        scanned = Path(self.tmp.name) / "scanned"
        scanned.mkdir()
        (scanned / "copy.cpp").write_text("int a;\n")
        code, out = self.run_tool("scan", str(self.manifest), str(scanned), "--max-bytes", "3")
        self.assertEqual(code, 0)
        self.assertIn("over the size cap", out)

    def test_symlinks_not_followed(self):
        self.build()
        outside = Path(self.tmp.name) / "outside"
        outside.mkdir()
        (outside / "copy.cpp").write_text("int a;\n")
        scanned = Path(self.tmp.name) / "scanned"
        scanned.mkdir()
        os.symlink(outside, scanned / "dirlink")
        os.symlink(outside / "copy.cpp", scanned / "filelink.cpp")
        code, out = self.run_tool("scan", str(self.manifest), str(scanned))
        self.assertEqual(code, 0)
        self.assertIn("0 files scanned", out)

    def test_unreadable_is_counted(self):
        self.build()
        scanned = Path(self.tmp.name) / "scanned"
        scanned.mkdir()
        secret = scanned / "secret.cpp"
        secret.write_text("int c;\n")
        secret.chmod(0)
        self.addCleanup(secret.chmod, 0o600)
        code, out = self.run_tool("scan", str(self.manifest), str(scanned))
        self.assertEqual(code, 0)
        if os.geteuid() != 0:
            self.assertIn("1 files unreadable", out)

class LaunchRefusalTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        base = Path(self.tmp.name).resolve()
        self.home = base / "home"
        self.repo = base / "repo"
        (self.home / ".claude").mkdir(parents=True)
        (self.home / ".ta").mkdir()
        (self.repo / "build" / "scratch" / "t").mkdir(parents=True)
        (self.repo / "src").mkdir()
        (base / "other").mkdir()
        self.roots = [self.repo]

    def mount(self, path, role="tree"):
        return ln.check_mount(path, role, self.roots, self.home)

    def test_accepts_scratch_and_outside_directories(self):
        self.assertEqual(self.mount(self.repo / "build" / "scratch" / "t"), self.repo / "build" / "scratch" / "t")
        self.assertEqual(self.mount(Path(self.tmp.name) / "other"), Path(self.tmp.name).resolve() / "other")

    def test_refuses_the_repository_and_its_parts(self):
        for bad in (self.repo, self.repo / "src", self.repo / "build", self.repo / "build" / "scratch"):
            with self.assertRaises(ln.Refusal, msg=str(bad)):
                self.mount(bad)

    def test_refuses_ancestors_of_the_repository_and_home(self):
        for bad in (self.repo.parent, Path("/"), self.home):
            with self.assertRaises(ln.Refusal, msg=str(bad)):
                self.mount(bad)

    def test_refuses_credential_and_memory_directories(self):
        for bad in (self.home / ".claude", self.home / ".ta"):
            with self.assertRaises(ln.Refusal):
                self.mount(bad)

    def test_refuses_a_build_without_the_replayer(self):
        build = self.repo / "build" / "modern"
        build.mkdir(parents=True)
        with self.assertRaises(ln.Refusal):
            ln.check_host_build(build)
        (build / "wasmtime_host.dll").write_bytes(b"")
        with self.assertRaises(ln.Refusal) as caught:
            ln.check_host_build(build)
        self.assertIn("replay_native_test", str(caught.exception))
        (build / "replay_native_test.exe").write_bytes(b"")
        ln.check_host_build(build)

    def test_refuses_a_missing_directory(self):
        with self.assertRaises(ln.Refusal):
            self.mount(self.repo / "nope")

    def test_nested_worktree_uses_its_own_scratch(self):
        inner = self.repo / ".worktrees" / "w"
        (inner / "build" / "scratch" / "x").mkdir(parents=True)
        (inner / "src").mkdir()
        roots = [self.repo, inner]
        ln.check_mount(inner / "build" / "scratch" / "x", "tree", roots, self.home)
        with self.assertRaises(ln.Refusal):
            ln.check_mount(inner / "src", "tree", roots, self.home)

    def test_tree_needs_its_own_git_without_the_decompilation_remote(self):
        tree = Path(self.tmp.name) / "other"
        with self.assertRaises(ln.Refusal):
            ln.check_tree(tree)
        (tree / ".git").mkdir()
        (tree / ".git" / "config").write_text("[remote \"origin\"]\n\turl = https://github.com/ozgb/btm.git\n")
        ln.check_tree(tree)
        (tree / ".git" / "config").write_text("[remote \"origin\"]\n\turl = https://github.com/x/Byte-Tactics.git\n")
        with self.assertRaises(ln.Refusal):
            ln.check_tree(tree)

    def test_overlapping_mounts(self):
        a = Path(self.tmp.name)
        with self.assertRaises(ln.Refusal):
            ln.check_disjoint(("tree", a), ("data kit", a / "other"))
        with self.assertRaises(ln.Refusal):
            ln.check_disjoint(("tree", a / "home"), ("data kit", a / "other"), ("session", a / "home" / "s"))
        ln.check_disjoint(("tree", a / "home"), ("data kit", a / "other"))

    def test_session_directory_gets_the_mount_rules(self):
        scratch = self.repo / "build" / "scratch" / "t"
        self.assertEqual(self.mount(scratch, "session"), scratch)
        for bad in (self.repo / "src", self.home / ".claude", self.repo):
            with self.assertRaises(ln.Refusal, msg=str(bad)):
                self.mount(bad, "session")
        manifest = Path(self.tmp.name) / "m.txt"
        (self.repo / "src" / "a.c").write_text("secret\n")
        manifest.write_text(f"{mf.sha256_file(self.repo / 'src' / 'a.c')}  src/a.c\n")
        (scratch / "copy.txt").write_text("secret\n")
        with contextlib.redirect_stdout(io.StringIO()):
            with self.assertRaises(ln.Refusal):
                ln.check_scan_clean(manifest, scratch)

    def test_canary_directory_must_be_gone_before_the_agent_starts(self):
        calls = []

        def runner(argv, **kw):
            calls.append(argv[argv.index("--") + 1:])
            return subprocess.CompletedProcess(argv, self.still_there if argv[-4] == "test" else 0)

        self.still_there = 0
        self.assertEqual(ln.remove_canary("vm", runner), 0)
        self.assertEqual(calls, [["rm", "-rf", "/opt/canary"], ["test", "!", "-e", "/opt/canary"]])
        self.still_there = 1
        self.assertEqual(ln.remove_canary("vm", runner), 1)

    def test_allowlist_rules(self):
        ln.check_allowlist_text("api.anthropic.com\nindex.crates.io\n")
        for bad in ("", "github.com\n", "api.github.com\n", "raw.githubusercontent.com\n", "10.0.0.1:80\n"):
            with self.assertRaises(ln.Refusal, msg=bad):
                ln.check_allowlist_text(bad)
        ln.check_allowlist_text("notgithub.com\n")

    def test_api_key_variable_name(self):
        ln.check_api_key_env(None)
        ln.check_api_key_env("ANTHROPIC_API_KEY_IMPL")
        for bad in ("GH_TOKEN", "SSH_AUTH_SOCK", "OPENAI_API_KEY"):
            with self.assertRaises(ln.Refusal):
                ln.check_api_key_env(bad)

    def test_refuses_a_mount_holding_a_manifest_file(self):
        root = Path(self.tmp.name) / "m"
        (root / "src").mkdir(parents=True)
        (root / "src" / "a.cpp").write_text("secret\n")
        manifest = Path(self.tmp.name) / "manifest.txt"
        mf.build(root, manifest, [])
        leaked = Path(self.tmp.name) / "tree-with-copy"
        leaked.mkdir()
        (leaked / "renamed.txt").write_text("secret\n")
        with contextlib.redirect_stdout(io.StringIO()):
            with self.assertRaises(ln.Refusal):
                ln.check_scan_clean(manifest, leaked)
            ln.check_scan_clean(manifest, self.home)

    def test_create_argv_has_exactly_the_mounts_and_no_network(self):
        argv = ln.create_argv("n", "/i.smolmachine", "/t", "/d", "/s", "/p.sock")
        ln.check_argv(argv)
        self.assertNotIn("--net", argv)
        self.assertEqual(argv.count("-v"), 4)
        self.assertFalse([a for a in argv if "sync" in a])
        for extra in ("--net", "--ssh-agent", "--allow-system-mounts", "--allow-host-loopback"):
            with self.assertRaises(ln.Refusal):
                ln.check_argv(argv + [extra])
        with self.assertRaises(ln.Refusal):
            ln.check_argv(argv + ["-v", "/home:/home"])

    def test_review_session_mounts_work_read_only(self):
        argv = ln.create_argv("n", "/i.smolmachine", "/t", "/d", "/s", "/p.sock", work_read_only=True)
        ln.check_argv(argv)
        self.assertIn("/t:/work:ro", argv)
        self.assertNotIn("/t:/work", argv)
        review = ln.broker_argv("/s", "/g", "/i.smolmachine", review=True)
        self.assertIn("--review", review)
        self.assertNotIn("--core-image", review)
        self.assertNotIn("--review", ln.broker_argv("/s"))
        self.assertEqual(ln.broker_env()["WINEARCH"], "win64")

    def test_review_report_is_handed_in_byte_for_byte(self):
        with tempfile.TemporaryDirectory() as tmp:
            reviewer = bk.prepare(Path(tmp) / "r")
            session = bk.prepare(Path(tmp) / "s")
            (reviewer / "outbox" / bk.REVIEW_NAME).write_bytes(b"# Findings\n1. x\n")
            bk.take_review(reviewer)
            report = reviewer / bk.REVIEW_NAME
            ln.hand_in_review(report, session)
            self.assertEqual((session / "inbox" / bk.REVIEW_NAME).read_bytes(), b"# Findings\n1. x\n")

    def test_only_the_report_the_broker_took_is_handed_in(self):
        with tempfile.TemporaryDirectory() as tmp:
            reviewer = bk.prepare(Path(tmp) / "r")
            session = bk.prepare(Path(tmp) / "s")
            (reviewer / "outbox" / bk.REVIEW_NAME).write_bytes(b"# Findings\n1. x\n")
            bk.take_review(reviewer)
            report = reviewer / bk.REVIEW_NAME
            link = Path(tmp) / bk.REVIEW_NAME
            link.symlink_to(report)
            retyped = Path(tmp) / "other" / bk.REVIEW_NAME
            retyped.parent.mkdir()
            retyped.write_bytes(b"# Findings\n1. x\n")
            renamed = reviewer / "notes.md"
            renamed.write_bytes(report.read_bytes())
            linked_dir = Path(tmp) / "linked"
            linked_dir.symlink_to(reviewer)
            for path in (link, retyped, renamed, linked_dir / bk.REVIEW_NAME):
                with self.assertRaises(ln.Refusal):
                    ln.hand_in_review(path, session)
            (reviewer / bk.REVIEW_STATE).write_bytes(b"\xff\xfe")
            with self.assertRaises(ln.Refusal):
                ln.hand_in_review(report, session)
            bk.take_review(reviewer)
            report.write_bytes(b"# Findings\n1. x, edited\n")
            with self.assertRaises(ln.Refusal):
                ln.hand_in_review(report, session)
            self.assertFalse((session / "inbox" / bk.REVIEW_NAME).exists())

    def test_check_log_outcome_is_recorded(self):
        with tempfile.TemporaryDirectory() as tmp:
            for code, verdict in ((0, "check-log: pass"), (1, "check-log: fail (exit 1)")):
                runner = lambda argv, **kw: subprocess.CompletedProcess(argv, code, "out\n", "")
                with contextlib.redirect_stdout(io.StringIO()):
                    self.assertEqual(ln.record_check_log(tmp, Path(tmp) / "proxy.log", "allow.txt", runner), code == 0)
                self.assertTrue((Path(tmp) / "check-log.txt").read_text().endswith(verdict + "\n"))

    def test_review_and_review_report_exclude_each_other(self):
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            ln.main(["--tree", "/t", "--datakit", "/d", "--image", "/i", "--review", "--review-report", "/r", "--", "true"])


class KitVersionTests(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="kitver-"))
        self.addCleanup(shutil.rmtree, self.dir, ignore_errors=True)
        self.repo = self.dir / "repo"
        self.kit = self.dir / "kit"
        self.kit.mkdir()
        (self.repo / "reference").mkdir(parents=True)
        (self.repo / "tools" / "corecases").mkdir(parents=True)
        (self.repo / "tools" / "coregate.py").write_text("one\n")
        (self.repo / "reference" / "a.csv").write_text("a\n")
        self.git("init", "-q")
        self.git("add", "-A")
        self.git("-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false", "commit", "-q", "-m", "x")
        self.git("tag", "interfaces-v1")
        self.git("tag", "reference-traces-v1")
        self.manifest({"interfaces": "interfaces-v1", "reference_traces": "reference-traces-v1"})

    def git(self, *args):
        subprocess.run(["git", "-C", str(self.repo), *args], check=True, capture_output=True)

    def manifest(self, version):
        (self.kit / "MANIFEST.json").write_text(json.dumps({"version": version}))

    def test_a_matching_kit_passes(self):
        self.assertEqual(ln.check_kit_version(self.kit, self.repo),
                         {"interfaces": "interfaces-v1", "reference_traces": "reference-traces-v1"})

    def test_a_kit_of_a_tag_the_checkout_lacks_is_refused_naming_both(self):
        self.manifest({"interfaces": "interfaces-v2", "reference_traces": "reference-traces-v1"})
        with self.assertRaises(ln.Refusal) as caught:
            ln.check_kit_version(self.kit, self.repo)
        self.assertIn("interfaces-v2", str(caught.exception))
        self.assertIn("reference-traces-v1", str(caught.exception))

    def test_a_checkout_whose_reference_or_gate_differs_is_refused(self):
        (self.repo / "reference" / "a.csv").write_text("b\n")
        with self.assertRaises(ln.Refusal) as caught:
            ln.check_kit_version(self.kit, self.repo)
        self.assertIn("reference/a.csv", str(caught.exception))
        (self.repo / "reference" / "a.csv").write_text("a\n")
        (self.repo / "tools" / "coregate.py").write_text("two\n")
        with self.assertRaises(ln.Refusal):
            ln.check_kit_version(self.kit, self.repo)

    def test_an_untagged_or_missing_manifest_is_refused(self):
        self.manifest(None)
        with self.assertRaises(ln.Refusal):
            ln.check_kit_version(self.kit, self.repo)
        (self.kit / "MANIFEST.json").unlink()
        with self.assertRaises(ln.Refusal):
            ln.check_kit_version(self.kit, self.repo)

    def test_the_broker_names_the_kit_in_each_result(self):
        session = self.dir / "session"
        (session / "inbox").mkdir(parents=True)
        self.assertIsNone(bk.gate_kit(session))
        ln.record_launch(session, self.kit / "MANIFEST.json", self.kit, {"interfaces": "interfaces-v1", "reference_traces": "reference-traces-v1"})
        self.assertEqual(bk.gate_kit(session)["interfaces"], "interfaces-v1")


class NanolatheMountTests(unittest.TestCase):
    ALLOWED = (
        list(ln.NANOLATHE_FILES)
        + ["vfs/vfs.go", "vfs/hpi.go", "formats/tdf.go", "formats/tdf_test.go"]
    )
    OUTSIDE = ["internal/cob/vm.go", "internal/sim/numeric/num.go", "research/retail-executable-spec/a.md",
               "research/formats/tad.md", "formats/zrb/audio.go", "main.go"]

    def git(self, *args):
        env = {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}
        out = subprocess.run(["git", "-C", str(self.repo), "-c", "user.name=t", "-c", "user.email=t@x", *args],
                             check=True, capture_output=True, text=True, env=env)
        return out.stdout.strip()

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        base = Path(self.tmp.name).resolve()
        self.repo = base / "nano"
        for rel in self.ALLOWED + self.OUTSIDE:
            path = self.repo / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(f"contents of {rel}\n")
        self.git("init", "-q", "-b", "main")
        self.git("add", "-A")
        self.git("commit", "-qm", "pin")
        self.pin = self.git("rev-parse", "HEAD")
        self.kit = base / "kit"
        (self.kit / "spec").mkdir(parents=True)
        (self.kit / "spec" / "a.md").write_text("kit\n")
        self.out = base / "session" / "data"
        self.out.parent.mkdir()

    def build(self):
        return ln.build_data_dir(self.kit, self.repo, self.out, self.pin)

    def files(self, root):
        return sorted(str(p.relative_to(root)) for p in root.rglob("*") if p.is_file())

    def test_only_the_listed_paths_are_exposed(self):
        self.build()
        shown = self.files(self.out / ln.NANOLATHE_GUEST)
        self.assertEqual(shown, sorted(self.ALLOWED))
        for rel in self.OUTSIDE:
            self.assertFalse((self.out / ln.NANOLATHE_GUEST / rel).exists(), rel)
        self.assertEqual((self.out / "spec" / "a.md").read_text(), "kit\n")
        self.assertEqual(self.files(self.out), sorted(["spec/a.md"] + [f"{ln.NANOLATHE_GUEST}/{r}" for r in self.ALLOWED]))
        self.assertEqual((self.out / ln.NANOLATHE_GUEST / "vfs" / "vfs.go").read_text(), "contents of vfs/vfs.go\n")
        self.assertFalse((self.out / ln.NANOLATHE_GUEST / "vfs" / "vfs.go").stat().st_mode & 0o222)

    def test_the_kit_is_not_changed_and_a_rebuild_replaces_the_directory(self):
        self.build()
        (self.out / "stale").write_text("x")
        self.build()
        self.assertFalse((self.out / "stale").exists())
        self.assertEqual(self.files(self.kit), ["spec/a.md"])

    def test_refuses_a_checkout_not_at_the_pin(self):
        (self.repo / "main.go").write_text("later\n")
        self.git("commit", "-qam", "later")
        with self.assertRaises(ln.Refusal) as caught:
            self.build()
        self.assertIn("pinned commit", str(caught.exception))
        self.assertFalse(self.out.exists())

    def test_refuses_a_directory_that_is_not_a_checkout(self):
        plain = Path(self.tmp.name) / "plain"
        plain.mkdir()
        with self.assertRaises(ln.Refusal):
            ln.build_data_dir(self.kit, plain, self.out, self.pin)
        inner = self.repo / "vfs"
        with self.assertRaises(ln.Refusal):
            ln.build_data_dir(self.kit, inner, self.out, self.pin)

    def test_refuses_a_changed_allowed_file(self):
        (self.repo / "vfs" / "vfs.go").write_text("edited\n")
        with self.assertRaises(ln.Refusal) as caught:
            self.build()
        self.assertIn("differs", str(caught.exception))

    def test_a_changed_file_outside_the_list_does_not_matter(self):
        (self.repo / "main.go").write_text("edited\n")
        self.build()

    def test_refuses_a_missing_allowed_file(self):
        (self.repo / "NOTICE.md").unlink()
        with self.assertRaises(ln.Refusal) as caught:
            self.build()
        self.assertIn("missing", str(caught.exception))

    def test_refuses_a_symlinked_allowed_file(self):
        target = Path(self.tmp.name) / "elsewhere"
        target.write_text(f"contents of LICENSE\n")
        (self.repo / "LICENSE").unlink()
        (self.repo / "LICENSE").symlink_to(target)
        with self.assertRaises(ln.Refusal):
            self.build()
        self.assertFalse(self.out.exists())

    def test_refuses_a_file_behind_a_symlinked_directory(self):
        moved = Path(self.tmp.name) / "moved-vfs"
        (self.repo / "vfs").rename(moved)
        (self.repo / "vfs").symlink_to(moved)
        with self.assertRaises(ln.Refusal):
            self.build()

    def test_refuses_a_symlink_at_the_pinned_commit(self):
        (self.repo / "vfs" / "link.go").symlink_to("vfs.go")
        self.git("add", "-A")
        self.git("commit", "-qm", "link")
        with self.assertRaises(ln.Refusal) as caught:
            ln.build_data_dir(self.kit, self.repo, self.out, self.git("rev-parse", "HEAD"))
        self.assertIn("not a regular file", str(caught.exception))

    def test_refuses_a_pin_that_lacks_a_listed_path(self):
        self.git("rm", "-q", "-r", "formats")
        self.git("commit", "-qm", "no formats")
        with self.assertRaises(ln.Refusal) as caught:
            ln.build_data_dir(self.kit, self.repo, self.out, self.git("rev-parse", "HEAD"))
        self.assertIn("lacks", str(caught.exception))

    def test_refuses_a_kit_that_has_third_party(self):
        (self.kit / "third_party").mkdir()
        with self.assertRaises(ln.Refusal):
            self.build()

    def tampered_commit(self, name, kind="blob"):
        """Return a commit like HEAD whose vfs tree also has an entry called name (bytes), made with plumbing."""
        def run(*args, data=None):
            env = {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1", "GIT_AUTHOR_NAME": "t",
                   "GIT_AUTHOR_EMAIL": "t@x", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@x"}
            return subprocess.run(["git", "-C", str(self.repo), *args], input=data, capture_output=True, check=True, env=env).stdout

        def entries(tree):
            out = []
            for item in run("ls-tree", "-z", tree).split(b"\0"):
                if item:
                    meta, _, entry_name = item.partition(b"\t")
                    mode, _, sha = meta.split()
                    out.append((mode, entry_name, bytes.fromhex(sha.decode())))
            return out

        def write_tree(items):
            raw = b"".join(mode + b" " + entry_name + b"\0" + sha for mode, entry_name, sha in items)
            return run("hash-object", "-w", "-t", "tree", "--literally", "--stdin", data=raw).strip().decode()

        blob = run("hash-object", "-w", "--stdin", data=b"evil\n").strip().decode()
        extra = (b"100644", name, bytes.fromhex(blob))
        if kind == "tree":
            sub = write_tree([(b"100644", b"evil.go", bytes.fromhex(blob))])
            extra = (b"40000", name, bytes.fromhex(sub))
        vfs = write_tree(entries("HEAD:vfs") + [extra])
        root = write_tree([(m, n, bytes.fromhex(vfs) if n == b"vfs" else s) for m, n, s in entries("HEAD")])
        return run("commit-tree", root, "-p", "HEAD", "-m", "tampered").strip().decode()

    def test_refuses_path_components_that_leave_the_directory(self):
        for name, kind in ((b"..", "tree"), (b".", "tree"), (b".git", "tree"), (b"..", "blob")):
            commit = self.tampered_commit(name, kind)
            self.git("update-ref", "refs/heads/main", commit)
            with self.assertRaises(ln.Refusal, msg=str(name)) as caught:
                ln.build_data_dir(self.kit, self.repo, self.out, commit)
            self.assertIn("component", str(caught.exception))
            self.assertFalse(self.out.exists())
            self.git("update-ref", "refs/heads/main", self.pin)
        self.assertFalse((self.out.parent / "evil.go").exists())

    def test_a_replace_ref_does_not_change_the_tree(self):
        commit = self.tampered_commit(b"..", "tree")
        self.git("replace", self.pin, commit)
        self.build()
        self.assertEqual(self.files(self.out / ln.NANOLATHE_GUEST), sorted(self.ALLOWED))
        self.assertFalse((self.out / ln.NANOLATHE_GUEST / "evil.go").exists())

    def test_refuses_a_path_that_is_not_utf8(self):
        commit = self.tampered_commit(b"\xff.go")
        self.git("update-ref", "refs/heads/main", commit)
        with self.assertRaises(ln.Refusal) as caught:
            ln.build_data_dir(self.kit, self.repo, self.out, commit)
        self.assertIn("UTF-8", str(caught.exception))

    def test_the_new_directories_are_read_only_to_everyone_but_readable(self):
        self.build()
        root = self.out / ln.NANOLATHE_GUEST
        for directory in (self.out / "third_party", root, root / "vfs", root / "research" / "formats", root / "internal" / "cob"):
            self.assertEqual(directory.stat().st_mode & 0o777, 0o555, str(directory))
        self.build()

    def test_wanted_paths_are_exactly_the_decision(self):
        for rel in self.ALLOWED:
            self.assertTrue(ln.nanolathe_wanted(rel), rel)
        for rel in self.OUTSIDE + ["internal/cob/vm_test.go", "formats/sub/x.go", "formats/x.txt", "vfsx/a.go", "research/formats/zrb.md"]:
            self.assertFalse(ln.nanolathe_wanted(rel), rel)

    def test_refuses_the_option_with_review(self):
        args = mock.Mock(nanolathe="/n", review=True)
        with self.assertRaises(ln.Refusal):
            ln.check_options(args)
        ln.check_options(mock.Mock(nanolathe="/n", review=False))
        ln.check_options(mock.Mock(nanolathe=None, review=True))
        with contextlib.redirect_stderr(io.StringIO()):
            code = ln.main(["--tree", "/t", "--datakit", "/d", "--image", "/i", "--review", "--nanolathe", "/n", "--", "true"])
        self.assertEqual(code, 2)

    def test_refuses_overlaps_and_protected_places(self):
        home = Path(self.tmp.name) / "home"
        (home / ".ta").mkdir(parents=True)
        roots = [Path(self.tmp.name) / "repo"]
        roots[0].mkdir()
        for bad in (home / ".ta", roots[0], home):
            with self.assertRaises(ln.Refusal, msg=str(bad)):
                ln.check_mount(bad, "nanolathe", roots, home)
        ln.check_mount(self.repo, "nanolathe", roots, home)
        with self.assertRaises(ln.Refusal):
            ln.check_disjoint(("data kit", self.kit), ("nanolathe", self.kit / "n"))
        with self.assertRaises(ln.Refusal):
            ln.check_disjoint(("session", self.out.parent), ("nanolathe", self.out.parent.parent))

    def test_argv_is_the_same_four_mounts_with_the_derived_directory(self):
        plain = ln.create_argv("n", "/i.smolmachine", "/t", "/k", "/s", "/p.sock")
        derived = ln.create_argv("n", "/i.smolmachine", "/t", "/s/data", "/s", "/p.sock")
        for argv in (plain, derived):
            ln.check_argv(argv)
            self.assertEqual(argv.count("-v"), 4)
        self.assertIn("/s/data:/data:ro", derived)
        self.assertFalse([a for a in derived if "third_party" in a or "nanolathe" in a])
        with self.assertRaises(ln.Refusal):
            ln.check_argv(derived + ["-v", f"{self.repo}:/data/{ln.NANOLATHE_GUEST}:ro"])
        with self.assertRaises(ln.Refusal):
            ln.check_argv([a.replace("/data:ro", "/data") for a in derived])

    def test_a_session_mounts_the_derived_directory_only_with_the_option(self):
        base = Path(self.tmp.name)
        tree = base / "tree"
        (tree / ".git").mkdir(parents=True)
        (tree / ".git" / "config").write_text("")
        image = base / "i.smolmachine"
        image.write_bytes(b"")
        creates = []

        def fake_run(cmd, **kw):
            if cmd[1:3] == ["machine", "create"]:
                creates.append(cmd)
            return subprocess.CompletedProcess(cmd, 0, "", "")

        proc = mock.Mock()
        proc.wait.return_value = 0
        real_popen = subprocess.Popen

        def fake_popen(cmd, *a, **kw):
            if "--log" in cmd:
                Path(cmd[cmd.index("--log") + 1]).write_text("")
            if isinstance(cmd, list) and any(str(c).endswith(("proxy.py", "broker.py")) for c in cmd):
                return proc
            return real_popen(cmd, *a, **kw)

        def launch(extra, session, kit=None, tree=tree):
            argv = ["--tree", str(tree), "--datakit", str(kit or self.kit), "--image", str(image), "--session", str(session),
                    "--host-credentials", str(base / "none"), "--api-key-env", "ANTHROPIC_TEST_KEY", *extra, "--", "true"]
            patches = [
                mock.patch.dict(os.environ, {"ANTHROPIC_TEST_KEY": "k"}),
                mock.patch.object(ln, "run", fake_run),
                mock.patch.object(subprocess, "Popen", fake_popen),
                mock.patch.object(ln, "repo_roots", return_value=[base / "unrelated-repo"]),
                mock.patch.object(ln, "check_host_build"),
                mock.patch.object(ln, "check_kit_version", return_value=None),
                mock.patch.object(ln, "wait_for", return_value=True),
                mock.patch.object(ln, "drop_network"),
                mock.patch.object(ln.broker, "GATE_LOCK", base / "sandbox-gate.lock"),
                mock.patch.object(ln.broker, "machines_up", lambda: [f"cr-{os.getpid()}"]),
                mock.patch.object(ln, "prepare_guest", return_value=subprocess.CompletedProcess([], 0)),
                mock.patch.object(ln, "run_canary", return_value=0),
                mock.patch.object(ln, "remove_canary", return_value=0),
                mock.patch.object(ln, "record_check_log", return_value=True),
                mock.patch.object(ln.mf, "build", lambda repo, out, extra: Path(out).write_text("")),
                mock.patch.object(ln, "SMOLVM", Path(sys.executable)),
                mock.patch.object(ln.os, "access", return_value=True),
                mock.patch.object(ln.Path, "home", return_value=base / "home"),
            ]
            with contextlib.ExitStack() as stack:
                for patch in patches:
                    stack.enter_context(patch)
                with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()) as err:
                    code = ln.main(argv)
                self.stderr = err.getvalue()
                return code

        self.assertEqual(launch([], base / "s0"), 0)
        self.assertIn(f"{self.kit}:/data:ro", creates[-1])
        self.assertFalse((base / "s0" / "data").exists())
        self.assertEqual(launch(["--nanolathe", str(self.repo)], base / "s1"), 2)
        self.assertEqual(len(creates), 1)
        with mock.patch.object(ln, "NANOLATHE_PIN", self.pin):
            inside_kit = self.kit / "spec"
            self.assertEqual(launch(["--nanolathe", str(inside_kit)], base / "s3"), 2)
            self.assertIn("overlap", self.stderr)
            nested_kit = self.repo / "kitdir"
            nested_kit.mkdir()
            self.assertEqual(launch(["--nanolathe", str(self.repo)], base / "s4", kit=nested_kit), 2)
            self.assertIn("overlap", self.stderr)
            self.assertEqual(launch(["--nanolathe", str(self.repo)], base / "s5", tree=self.repo), 2)
            self.assertIn("overlap", self.stderr)
            self.assertEqual(len(creates), 1)
            self.assertEqual(launch(["--nanolathe", str(self.repo)], base / "s2"), 0)
        self.assertIn(f"{base / 's2' / 'data'}:/data:ro", creates[-1])
        self.assertEqual(len(creates), 2)
        self.assertTrue((base / "s2" / "data" / ln.NANOLATHE_GUEST / "LICENSE").is_file())

    def test_the_derived_directory_is_scanned_for_the_manifest(self):
        self.build()
        manifest = Path(self.tmp.name) / "manifest.txt"
        secret = Path(self.tmp.name) / "secret.cpp"
        secret.write_text("secret\n")
        manifest.write_text(f"{mf.sha256_file(secret)}  src/secret.cpp\n")
        with contextlib.redirect_stdout(io.StringIO()):
            ln.check_scan_clean(manifest, self.out)
            (self.out / "third_party" / "nanolathe" / "NOTICE.md").chmod(0o644)
            (self.out / "third_party" / "nanolathe" / "NOTICE.md").write_text("secret\n")
            with self.assertRaises(ln.Refusal):
                ln.check_scan_clean(manifest, self.out)


class CanaryTests(unittest.TestCase):
    def test_host_paths(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertTrue(cn.check_host_paths([os.path.join(tmp, "absent")])[0])
            self.assertFalse(cn.check_host_paths([tmp])[0])

    def test_home_and_environment(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertTrue(cn.check_home(tmp)[0])
            os.mkdir(os.path.join(tmp, ".ssh"))
            self.assertFalse(cn.check_home(tmp)[0])

    def test_managed_settings_must_deny_the_web_tools(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "managed-settings.json"
            self.assertFalse(cn.check_managed_settings(path)[0])
            for text in ("not json", "{}", '{"permissions": {"deny": ["WebSearch"]}}', '{"permissions": {"allow": ["WebFetch"]}}'):
                path.write_text(text)
                self.assertFalse(cn.check_managed_settings(path)[0], text)
            path.write_text('{"permissions": {"deny": ["WebFetch", "WebSearch", "Bash(x)"]}}')
            self.assertTrue(cn.check_managed_settings(path)[0])
            shipped = Path(__file__).resolve().parent / "cleanroom" / "managed-settings.json"
            self.assertTrue(cn.check_managed_settings(shipped)[0])

    def test_scanner_selftest(self):
        self.assertTrue(cn.check_scanner_works(mf.DEFAULT_MAX)[0])

    def test_manifest_scan_check(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            (tmp / "f").write_text("x\n")
            manifest = tmp / "m"
            manifest.write_text(f"{mf.sha256_file(tmp / 'f')}  f\n")
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertFalse(cn.check_manifest_scan(manifest, [str(tmp)], mf.DEFAULT_MAX)[0])
            clean = tmp / "clean"
            clean.mkdir()
            (clean / "g").write_text("y\n")
            self.assertTrue(cn.check_manifest_scan(manifest, [str(clean)], mf.DEFAULT_MAX)[0])

    def test_proxy_refusal_check_against_a_unix_proxy(self):
        with tempfile.TemporaryDirectory() as tmp:
            sock = os.path.join(tmp, "p.sock")
            log = os.path.join(tmp, "log")

            async def scenario():
                server, proxy = await px.start({("api.example.com", 443)}, log, sock)
                result = await asyncio.get_running_loop().run_in_executor(None, cn.check_proxy_refuses, sock)
                server.close()
                proxy.log.close()
                return result

            ok, why = asyncio.run(scenario())
            self.assertTrue(ok, why)
            self.assertFalse(cn.check_proxy_refuses(os.path.join(tmp, "missing"))[0])
            records = [json.loads(line) for line in Path(log).read_text().splitlines()]
            self.assertEqual(len(records), len(cn.PROXY_REFUSED))
            self.assertTrue(all(r["status"] == 403 and r["client"] == "unix" for r in records))


def client_hello(name):
    """Return a minimal TLS ClientHello record naming a server."""
    host = name.encode()
    sni = b"\0\0" + (len(host) + 5).to_bytes(2, "big") + (len(host) + 3).to_bytes(2, "big") + b"\0" + len(host).to_bytes(2, "big") + host
    body = b"\3\3" + bytes(32) + b"\0" + b"\0\2\0\x2f" + b"\1\0" + len(sni).to_bytes(2, "big") + sni
    hello = b"\1" + len(body).to_bytes(3, "big") + body
    return b"\x16\3\1" + len(hello).to_bytes(2, "big") + hello


class SniTests(unittest.TestCase):
    def test_parse_sni(self):
        self.assertEqual(px.parse_sni(client_hello("API.Anthropic.com")), "api.anthropic.com")
        self.assertIsNone(px.parse_sni(b"GET / HTTP/1.1\r\n\r\n"))
        self.assertIsNone(px.parse_sni(client_hello("x")[:20]))
        self.assertIsNone(px.parse_sni(b""))

    def test_tunnel_needs_a_matching_server_name(self):
        with tempfile.TemporaryDirectory() as tmp:
            log = os.path.join(tmp, "log")

            async def one(port, name, echo_port, payload):
                reader, writer = await asyncio.open_connection("127.0.0.1", port)
                writer.write(f"CONNECT {name}:{echo_port} HTTP/1.1\r\n\r\n".encode())
                await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), 5)
                writer.write(payload)
                await writer.drain()
                data = await asyncio.wait_for(reader.read(len(payload)), 5)
                writer.close()
                return data

            async def scenario():
                async def echo(reader, writer):
                    while data := await reader.read(1024):
                        writer.write(data)
                        await writer.drain()
                    writer.close()

                echo_server = await asyncio.start_server(echo, "127.0.0.1", 0)
                echo_port = echo_server.sockets[0].getsockname()[1]
                server, proxy = await px.start({("api.example.test", echo_port)}, log, "127.0.0.1", 0)
                port = server.sockets[0].getsockname()[1]
                good = client_hello("API.example.test")
                results = [
                    await one(port, "api.example.test", echo_port, good),
                    await one(port, "api.example.test", echo_port, client_hello("evil.example.test")),
                    await one(port, "api.example.test", echo_port, b"GET / HTTP/1.1\r\n\r\n"),
                ]
                server.close()
                echo_server.close()
                proxy.log.close()
                return good, results

            async def public(host, port):
                return ["127.0.0.1"]

            with mock.patch.object(px, "resolve_public", public):
                good, results = asyncio.run(scenario())
            self.assertEqual(results, [good, b"", b""])
            events = [json.loads(line) for line in Path(log).read_text().splitlines()]
            refused = [r for r in events if r.get("event") == "sni_refused"]
            self.assertEqual([r["sni"] for r in refused], ["evil.example.test", None])


class ProxyHardeningTests(unittest.TestCase):
    def test_name_resolving_to_loopback_is_refused_with_502(self):
        with tempfile.TemporaryDirectory() as tmp:
            log = os.path.join(tmp, "log")

            async def scenario():
                async def echo(reader, writer):
                    writer.close()

                echo_server = await asyncio.start_server(echo, "127.0.0.1", 0)
                echo_port = echo_server.sockets[0].getsockname()[1]
                server, proxy = await px.start({("localhost", echo_port)}, log, "127.0.0.1", 0)
                port = server.sockets[0].getsockname()[1]
                reader, writer = await asyncio.open_connection("127.0.0.1", port)
                writer.write(f"CONNECT localhost:{echo_port} HTTP/1.1\r\n\r\n".encode())
                head = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), 5)
                writer.close()
                server.close()
                echo_server.close()
                proxy.log.close()
                return head

            self.assertTrue(asyncio.run(scenario()).startswith(b"HTTP/1.1 502"))

    def test_reopen_writes_to_a_fresh_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            log = Path(tmp) / "log"
            proxy = px.Proxy(set(), log)
            proxy.write({"n": 1})
            os.replace(log, Path(tmp) / "old")
            proxy.reopen()
            proxy.write({"n": 2})
            proxy.log.close()
            self.assertEqual(json.loads(log.read_text())["n"], 2)
            self.assertEqual(json.loads((Path(tmp) / "old").read_text())["n"], 1)


class BrokerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.session = bk.prepare(Path(self.tmp.name) / "s")

    def request(self, name, wasm=b"\0asm\1\0\0\0", subsystem="parser", ready=True):
        d = self.session / "outbox" / name
        d.mkdir()
        (d / "module.wasm").write_bytes(wasm)
        (d / "subsystem").write_text(subsystem + "\n")
        if ready:
            (d / "ready").write_text("")

    def test_stub_gate_answers_a_ready_request_once(self):
        self.request("r1")
        self.request("r2", ready=False)
        self.assertEqual(bk.process_mailbox(self.session, bk.stub_gate), ["r1"])
        result = json.loads((self.session / "inbox" / "r1.json").read_text())
        self.assertEqual(result["verdict"], bk.STUB_VERDICT)
        self.assertEqual(result["subsystem"], "parser")
        self.assertEqual(bk.process_mailbox(self.session, bk.stub_gate), [])
        self.assertFalse((self.session / "inbox" / "r2.json").exists())

    def test_bad_requests_get_an_error_result(self):
        self.request("bad1", wasm=b"not wasm")
        self.request("bad2", subsystem="../etc")
        self.request("bad3", subsystem="Parser")
        bk.process_mailbox(self.session, bk.stub_gate)
        for name in ("bad1", "bad2", "bad3"):
            self.assertIn("error", json.loads((self.session / "inbox" / f"{name}.json").read_text()))

    def test_no_gate_answers_every_request_with_an_error(self):
        self.request("r1")
        self.assertEqual(bk.process_mailbox(self.session, bk.no_gate, bk.no_gate), ["r1"])
        result = json.loads((self.session / "inbox" / "r1.json").read_text())
        self.assertEqual(result["error"], bk.NO_GATE)

    def test_review_is_taken_once(self):
        (self.session / "outbox" / bk.REVIEW_NAME).write_text("# Findings\n")
        self.assertIsNotNone(bk.take_review(self.session))
        self.assertIsNone(bk.take_review(self.session))
        self.assertEqual((self.session / bk.REVIEW_NAME).read_text(), "# Findings\n")
        (self.session / "outbox" / bk.REVIEW_NAME).write_text("# Findings\n2\n")
        self.assertIsNotNone(bk.take_review(self.session))
        self.assertEqual((self.session / bk.REVIEW_NAME).read_text(), "# Findings\n2\n")
        self.assertEqual((self.session / "broker.log").read_text().count("review:"), 2)

    def test_bad_reviews_are_refused(self):
        secret = Path(self.tmp.name) / "secret"
        secret.write_text("SECRET-DECOMPILED")
        review = self.session / "outbox" / bk.REVIEW_NAME
        review.symlink_to(secret)
        self.assertIsNone(bk.take_review(self.session))
        review.unlink()
        review.write_bytes(b"\xff\xfe")
        self.assertIsNone(bk.take_review(self.session))
        review.write_bytes(b"x" * (bk.MAX_REVIEW + 1))
        self.assertIsNone(bk.take_review(self.session))
        self.assertFalse((self.session / bk.REVIEW_NAME).exists())
        self.assertEqual((self.session / "broker.log").read_text().count("review refused"), 3)

    def test_a_refusal_is_logged_once_per_reason(self):
        (self.session / "outbox" / bk.REVIEW_NAME).write_bytes(b"\xff\xfe")
        for _ in range(3):
            self.assertIsNone(bk.take_review(self.session))
        self.assertEqual((self.session / "broker.log").read_text().count("review refused"), 1)

    def test_only_a_review_broker_takes_a_report(self):
        (self.session / "outbox" / bk.REVIEW_NAME).write_text("# Findings\n")
        bk.one_pass(self.session, gate=bk.stub_gate)
        self.assertFalse((self.session / bk.REVIEW_NAME).exists())
        bk.one_pass(self.session, gate=bk.no_gate, core_gate=bk.no_gate, review=True)
        self.assertTrue((self.session / bk.REVIEW_NAME).exists())

    def test_symlinked_module_is_refused(self):
        self.request("link")
        module = self.session / "outbox" / "link" / "module.wasm"
        module.unlink()
        module.symlink_to("/etc/passwd")
        bk.process_mailbox(self.session, bk.stub_gate)
        self.assertIn("error", json.loads((self.session / "inbox" / "link.json").read_text()))

    def commit(self, repo_dir, text):
        env = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}
        env = {**os.environ, **env, "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1"}
        (repo_dir / "f").write_text(text)
        subprocess.run(["git", "-C", str(repo_dir), "add", "f"], check=True, env=env)
        subprocess.run(["git", "-C", str(repo_dir), "commit", "-qm", text], check=True, env=env)

    def make_repo(self, name="work"):
        work = Path(self.tmp.name) / name
        subprocess.run(["git", "init", "-q", "-b", "impl/w", str(work)], check=True)
        return work

    def bundle(self, work, target, *revs):
        subprocess.run(["git", "-C", str(work), "bundle", "create", "-q", str(target), *revs], check=True)

    def head(self, ref="refs/heads/impl/w"):
        bare = self.session / "bare" / bk.REPO_NAME
        out = subprocess.run(["git", "--git-dir", str(bare), "rev-parse", "--verify", "-q", ref], capture_output=True, text=True)
        return out.stdout.strip()

    @unittest.skipUnless(shutil.which("git"), "needs git")
    def test_bundle_fetches_fast_forwards_and_refuses_the_rest(self):
        work = self.make_repo()
        outbox = self.session / "outbox" / bk.BUNDLE_NAME
        self.assertEqual(bk.sync_refs(self.session), "")
        self.commit(work, "one")
        self.bundle(work, outbox, "impl/w")
        bk.sync_refs(self.session)
        first = self.head()
        self.assertNotEqual(first, "")
        self.commit(work, "two")
        self.bundle(work, outbox, "impl/w")
        bk.sync_refs(self.session)
        second = self.head()
        self.assertNotEqual(first, second)
        subprocess.run(["git", "-C", str(work), "checkout", "-q", "--orphan", "other"], check=True)
        self.commit(work, "three")
        subprocess.run(["git", "-C", str(work), "branch", "-f", "impl/w", "other"], check=True)
        self.bundle(work, outbox, "impl/w")
        out = bk.sync_refs(self.session)
        self.assertEqual(self.head(), second)
        self.assertIn("rejected", out)
        self.assertIn("sync refused", (self.session / "broker.log").read_text())

    @unittest.skipUnless(shutil.which("git"), "needs git")
    def test_unchanged_bundle_is_processed_once(self):
        work = self.make_repo()
        self.commit(work, "one")
        self.bundle(work, self.session / "outbox" / bk.BUNDLE_NAME, "impl/w")
        bk.sync_refs(self.session)
        bk.sync_refs(self.session)
        self.assertEqual((self.session / "broker.log").read_text().count("sync:"), 1)

    @unittest.skipUnless(shutil.which("git"), "needs git")
    def test_symlinked_bundle_is_refused(self):
        host = self.make_repo("host")
        self.commit(host, "SECRET-DECOMPILED")
        real = Path(self.tmp.name) / "host.bundle"
        self.bundle(host, real, "impl/w")
        (self.session / "outbox" / bk.BUNDLE_NAME).symlink_to(real)
        bk.sync_refs(self.session)
        self.assertEqual(self.head(), "")
        self.assertIn("sync refused", (self.session / "broker.log").read_text())

    @unittest.skipUnless(shutil.which("git"), "needs git")
    def test_bundle_with_prerequisites_the_host_lacks_is_refused(self):
        host = self.make_repo("host")
        self.commit(host, "SECRET-DECOMPILED")
        self.commit(host, "later")
        self.bundle(host, self.session / "outbox" / bk.BUNDLE_NAME, "impl/w~1..impl/w")
        bk.sync_refs(self.session)
        self.assertEqual(self.head(), "")
        self.assertIn("does not verify", (self.session / "broker.log").read_text())

    @unittest.skipUnless(shutil.which("git"), "needs git")
    def test_old_sync_repository_attacks_reach_nothing(self):
        host = self.make_repo("host")
        self.commit(host, "SECRET-DECOMPILED")
        sync = self.session / "sync"
        sync.mkdir()
        (sync / bk.REPO_NAME).symlink_to(host / ".git")
        bk.process_mailbox(self.session, bk.stub_gate)
        bk.sync_refs(self.session)
        self.assertEqual(self.head(), "")
        (sync / bk.REPO_NAME).unlink()
        subprocess.run(["git", "init", "-q", "--bare", str(sync / bk.REPO_NAME)], check=True)
        info = sync / bk.REPO_NAME / "objects" / "info"
        info.mkdir(exist_ok=True)
        (info / "alternates").write_text(str(host / ".git" / "objects") + "\n")
        bk.sync_refs(self.session)
        self.assertEqual(self.head(), "")
        bare = self.session / "bare" / bk.REPO_NAME
        secret = subprocess.run(["git", "--git-dir", str(bare), "cat-file", "-t", self.host_head(host)], capture_output=True)
        self.assertNotEqual(secret.returncode, 0)

    def host_head(self, host):
        return subprocess.run(["git", "-C", str(host), "rev-parse", "impl/w"], capture_output=True, text=True, check=True).stdout.strip()

    @unittest.skipUnless(shutil.which("git"), "needs git")
    def test_hook_and_config_in_a_bundle_hand_over_do_not_run(self):
        work = self.make_repo()
        self.commit(work, "one")
        marker = Path(self.tmp.name) / "ran"
        hook = work / ".git" / "hooks" / "reference-transaction"
        hook.write_text(f"#!/bin/sh\ntouch {marker}\n")
        hook.chmod(0o755)
        self.bundle(work, self.session / "outbox" / bk.BUNDLE_NAME, "impl/w")
        bk.sync_refs(self.session)
        self.assertNotEqual(self.head(), "")
        self.assertFalse(marker.exists())

    def test_symlinked_request_directory_is_ignored(self):
        self.request("real")
        outbox = self.session / "outbox"
        (outbox / "link").symlink_to(outbox / "real")
        bk.process_mailbox(self.session, bk.stub_gate)
        self.assertTrue((self.session / "inbox" / "real.json").exists())
        self.assertFalse((self.session / "inbox" / "link.json").exists())

    def test_fifo_and_oversized_modules_are_refused(self):
        self.request("fifo")
        module = self.session / "outbox" / "fifo" / "module.wasm"
        module.unlink()
        os.mkfifo(module)
        self.request("big")
        with mock.patch.object(bk, "MAX_WASM", 4):
            bk.process_mailbox(self.session, bk.stub_gate)
        for name in ("fifo", "big"):
            self.assertIn("error", json.loads((self.session / "inbox" / f"{name}.json").read_text()))

    def test_files_in_the_outbox_are_not_requests(self):
        (self.session / "outbox" / ".btm.tmp").write_text("x")
        (self.session / "outbox" / bk.BUNDLE_NAME).write_text("x")
        self.assertEqual(bk.process_mailbox(self.session, bk.stub_gate), [])
        self.assertEqual(list((self.session / "inbox").iterdir()), [])


FAKE_TOKEN = "test-token-not-real"


def make_secret(directory, name, text, mode=0o600):
    path = Path(directory) / name
    path.write_text(text)
    path.chmod(mode)
    return path


class CredentialTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        self.host = self.dir / "host-credentials.json"

    def read(self, path, kind="oauth", environ=None):
        return ln.read_credential(path, kind, environ or {}, self.host)

    def test_oauth_and_api_key_names(self):
        key = make_secret(self.dir, "k", FAKE_TOKEN + "\n")
        self.assertEqual(self.read(key), ("CLAUDE_CODE_OAUTH_TOKEN", FAKE_TOKEN))
        self.assertEqual(self.read(key, "api-key"), ("ANTHROPIC_API_KEY", FAKE_TOKEN))
        with self.assertRaises(ln.Refusal):
            self.read(key, "other")

    def test_missing_empty_and_loose_files_are_refused(self):
        with self.assertRaises(ln.Refusal):
            self.read(self.dir / "absent")
        with self.assertRaises(ln.Refusal):
            self.read(make_secret(self.dir, "empty", " \n"))
        for mode in (0o640, 0o604, 0o644, 0o660):
            with self.assertRaises(ln.Refusal, msg=oct(mode)):
                self.read(make_secret(self.dir, f"m{mode:o}", FAKE_TOKEN, mode))
        with self.assertRaises(ln.Refusal):
            self.read(self.dir)

    def test_value_the_host_claude_code_uses_is_refused(self):
        key = make_secret(self.dir, "k", FAKE_TOKEN)
        for var in ("ANTHROPIC_API_KEY", "CLAUDE_CODE_OAUTH_TOKEN"):
            with self.assertRaises(ln.Refusal, msg=var):
                self.read(key, environ={var: FAKE_TOKEN})
        self.read(key, environ={"ANTHROPIC_API_KEY": "another-fake"})
        self.host.write_text(json.dumps({"claudeAiOauth": {"accessToken": FAKE_TOKEN}}))
        with self.assertRaises(ln.Refusal):
            self.read(key)
        self.host.write_text(json.dumps({"claudeAiOauth": {"accessToken": "different"}}))
        self.read(key)
        self.host.write_text("not json")
        self.read(key)

    def test_token_in_the_claude_config_dir_is_refused(self):
        config = self.dir / "cfg"
        config.mkdir()
        key = make_secret(self.dir, "k", FAKE_TOKEN)
        environ = {"CLAUDE_CONFIG_DIR": str(config)}
        self.read(key, environ=environ)
        (config / ".credentials.json").write_text(json.dumps({"claudeAiOauth": {"accessToken": FAKE_TOKEN}}))
        with self.assertRaises(ln.Refusal):
            self.read(key, environ=environ)
        self.read(key, environ={"CLAUDE_CONFIG_DIR": ""})
        self.read(key)

    def test_default_host_credentials_follow_home_at_call_time(self):
        home = self.dir / "home"
        (home / ".claude").mkdir(parents=True)
        (home / ".claude" / ".credentials.json").write_text(json.dumps({"claudeAiOauth": {"accessToken": FAKE_TOKEN}}))
        with mock.patch.dict(os.environ, {"HOME": str(home)}):
            self.assertEqual(ln.host_claude_tokens({}), {FAKE_TOKEN})

    def test_refusal_text_does_not_hold_the_value(self):
        key = make_secret(self.dir, "k", FAKE_TOKEN)
        with self.assertRaises(ln.Refusal) as caught:
            self.read(key, environ={"ANTHROPIC_API_KEY": FAKE_TOKEN})
        self.assertNotIn(FAKE_TOKEN, str(caught.exception))

    def test_session_may_be_checked_before_it_exists(self):
        base = self.dir / "repo"
        (base / "src").mkdir(parents=True)
        later = self.dir / "new-session"
        got = ln.check_mount(later, "session", [base], self.dir / "home", must_exist=False)
        self.assertEqual(got, later.resolve())
        self.assertFalse(later.exists())
        with self.assertRaises(ln.Refusal):
            ln.check_mount(base / "src" / "s", "session", [base], self.dir / "home", must_exist=False)
        self.assertFalse((base / "src" / "s").exists())

    def test_bt_cleanroom_directory_is_never_mounted(self):
        home = self.dir / "home"
        vault = home / ".config" / "bt-cleanroom"
        vault.mkdir(parents=True)
        (self.dir / "repo").mkdir()
        for bad in (vault, vault.parent, home):
            with self.assertRaises(ln.Refusal, msg=str(bad)):
                ln.check_mount(bad, "tree", [self.dir / "repo"], home)
        inside = vault / "sub"
        inside.mkdir()
        with self.assertRaises(ln.Refusal):
            ln.check_mount(inside, "tree", [self.dir / "repo"], home)
        self.assertIn(str(vault), ln.host_paths([], home))

    def test_claude_config_dir_is_never_mounted(self):
        home = self.dir / "home"
        config = self.dir / "elsewhere" / "claude-cfg"
        (config / "sub").mkdir(parents=True)
        home.mkdir()
        (self.dir / "repo").mkdir()
        self.assertIsNone(ln.claude_config_dir({}))
        self.assertIsNone(ln.claude_config_dir({"CLAUDE_CONFIG_DIR": ""}))
        found = ln.claude_config_dir({"CLAUDE_CONFIG_DIR": str(config)})
        self.assertEqual(found, config.resolve())
        ln.check_mount(config, "tree", [self.dir / "repo"], home)
        for bad in (config, config.parent, config / "sub"):
            with self.assertRaises(ln.Refusal, msg=str(bad)):
                ln.check_mount(bad, "tree", [self.dir / "repo"], home, config_dir=found)
        with self.assertRaises(ln.Refusal):
            ln.check_mount(config / "new", "session", [self.dir / "repo"], home, must_exist=False, config_dir=found)
        self.assertIn(str(found), ln.host_paths([], home, found))
        self.assertNotIn(str(found), ln.host_paths([], home))

    def test_canary_finds_the_directory_in_the_guest_home(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertTrue(cn.check_home(tmp)[0])
            os.makedirs(os.path.join(tmp, ".config", "bt-cleanroom"))
            self.assertFalse(cn.check_home(tmp)[0])

    def test_check_log_counts_refused_server_names(self):
        log = self.dir / "p.log"
        allow = self.dir / "allow.txt"
        allow.write_text("a.example\n")
        records = [{"method": "CONNECT", "target": "a.example:443", "allowed": True, "status": 200},
                   {"event": "sni_refused", "target": "a.example:443", "sni": "evil.example"}]
        log.write_text("".join(json.dumps(r) + "\n" for r in records))
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = px.main(["--check-log", str(log), "--allow", str(allow)])
        self.assertEqual(code, 1)
        self.assertIn("1 tunnels refused", out.getvalue())


class FakeGate:
    """A judge that writes result.json, logs/ and a stray file the way oraclegate does."""

    def __init__(self, directory):
        self.path = Path(directory) / "fake_gate.py"
        self.path.write_text(
            "import json, sys\nfrom pathlib import Path\n"
            "out = Path(sys.argv[sys.argv.index('--out') + 1])\n"
            "(out / 'logs').mkdir()\n(out / 'logs' / 'reference.txt').write_text('REFERENCE-VALUES')\n"
            "(out / 'runtime').mkdir()\n(out / 'extra.txt').write_text('EXTRA')\n"
            "mode = sys.argv[sys.argv.index('--subsystem') + 1]\n"
            "if mode == 'silent':\n    sys.exit(3)\n"
            "(out / 'result.json').write_text(json.dumps({'verdict': 'equal', 'subsystem': mode}))\n"
            "print('LOG-ONLY-TEXT')\n"
        )

    def command(self):
        return [sys.executable, str(self.path)]


class RealGateTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.session = bk.prepare(Path(self.tmp.name) / "s")
        self.fake = FakeGate(self.tmp.name)

    def request(self, name, subsystem):
        d = self.session / "outbox" / name
        d.mkdir()
        (d / "module.wasm").write_bytes(b"\0asm\1\0\0\0")
        (d / "subsystem").write_text(subsystem + "\n")
        (d / "ready").write_text("")

    def test_only_result_json_crosses(self):
        self.request("r1", "wind_meteors")
        gate = bk.make_gate(self.session, self.fake.command())
        self.assertEqual(bk.process_mailbox(self.session, gate), ["r1"])
        inbox = sorted(p.name for p in (self.session / "inbox").iterdir())
        self.assertEqual(inbox, ["r1.json"])
        result = json.loads((self.session / "inbox" / "r1.json").read_text())
        self.assertEqual(result["verdict"], "equal")
        self.assertEqual(result["subsystem"], "wind_meteors")
        text = (self.session / "inbox" / "r1.json").read_text()
        for secret in ("REFERENCE-VALUES", "LOG-ONLY-TEXT", "EXTRA"):
            self.assertNotIn(secret, text)
        kept = self.session / "gate" / "r1" / "out" / "logs" / "reference.txt"
        self.assertTrue(kept.exists())

    def test_game_dir_reaches_the_gate_command(self):
        rec = Path(self.tmp.name) / "argv.json"
        script = Path(self.tmp.name) / "rec.py"
        script.write_text(f"import json, sys\nopen({str(rec)!r}, 'w').write(json.dumps(sys.argv))\n")
        self.request("rg", "x")
        bk.process_mailbox(self.session, bk.make_gate(self.session, [sys.executable, str(script)], game_dir="/some/game"))
        argv = json.loads(rec.read_text())
        self.assertEqual(argv[argv.index("--game-dir") + 1], "/some/game")
        bk.process_mailbox(self.session, bk.make_gate(self.session, [sys.executable, str(script)]))
        self.request("rh", "x")
        bk.process_mailbox(self.session, bk.make_gate(self.session, [sys.executable, str(script)]))
        self.assertNotIn("--game-dir", json.loads(rec.read_text()))

    def test_launch_forwards_game_dir_to_the_broker(self):
        self.assertEqual(ln.broker_argv("/s", "/g")[-2:], ["--game-dir", "/g"])
        self.assertNotIn("--game-dir", ln.broker_argv("/s"))
        self.assertEqual(ln.broker_argv("/s", None, "/i")[-2:], ["--core-image", "/i"])

    def test_missing_result_is_an_error_without_the_logs(self):
        self.request("r2", "silent")
        gate = bk.make_gate(self.session, self.fake.command())
        bk.process_mailbox(self.session, gate)
        text = (self.session / "inbox" / "r2.json").read_text()
        self.assertIn("error", json.loads(text))
        self.assertNotIn("REFERENCE-VALUES", text)
        self.assertEqual(json.loads(text)["error"], "the gate wrote no usable result (exit 3)")

    def test_timeout_is_an_error(self):
        sleeper = Path(self.tmp.name) / "sleep.py"
        sleeper.write_text("import time\ntime.sleep(30)\n")
        self.request("r3", "x")
        gate = bk.make_gate(self.session, [sys.executable, str(sleeper)], timeout=1)
        bk.process_mailbox(self.session, gate)
        answer = json.loads((self.session / "inbox" / "r3.json").read_text())
        self.assertIn("timed out", answer["error"])
        self.assertEqual(answer["reason"], "host-timeout")

    def test_a_host_fault_crosses_as_an_error_naming_the_host(self):
        script = Path(self.tmp.name) / "host_fault.py"
        script.write_text(
            "import json, sys\nfrom pathlib import Path\n"
            "out = Path(sys.argv[sys.argv.index('--out') + 1])\n"
            "(out / 'result.json').write_text(json.dumps({'format': 4, 'subsystem': 'x', 'reason': 'host-runtime',"
            " 'error': 'wine: could not load kernel32.dll in /home/HOST-PATH', 'extra': 'LOG-ONLY-TEXT'}))\n"
            "sys.exit(2)\n")
        self.request("rf", "x")
        bk.process_mailbox(self.session, bk.make_gate(self.session, [sys.executable, str(script)]))
        text = (self.session / "inbox" / "rf.json").read_text()
        self.assertEqual(json.loads(text), {"gate": "oraclegate", "id": "rf", "reason": "host-runtime", "error": bk.HOST_REASONS["host-runtime"]})
        for secret in ("HOST-PATH", "LOG-ONLY-TEXT"):
            self.assertNotIn(secret, text)

    def test_an_error_with_another_reason_is_unknown(self):
        path = Path(self.tmp.name) / "r.json"
        path.write_text(json.dumps({"error": "/home/HOST-PATH", "reason": "free text"}))
        result = bk.filter_result(path, "i", 2)
        self.assertEqual(result["reason"], "unknown")
        self.assertNotIn("HOST-PATH", json.dumps(result))

    def test_the_host_reasons_are_oraclegates(self):
        self.assertEqual(bk.HOST_REASONS, og.HOST_ERRORS)

    def test_the_refusal_texts_and_classes_are_oraclegates(self):
        self.assertEqual(bk.REFUSAL_TEXT, og.REFUSAL_TEXT)
        self.assertEqual(bk.REFUSAL_CLASSES, {"module-load": og.LOAD_CLASSES, "module-trap": og.STOP_CLASSES})

    def refused(self, fields, gate="oraclegate"):
        path = Path(self.tmp.name) / "refused.json"
        path.write_text(json.dumps({"format": 5, "subsystem": "x", "verdict": "refused", **fields}))
        return bk.filter_result(path, "i", 2, gate)

    def test_a_loader_refusal_crosses_as_the_brokers_own_sentence(self):
        forged = "x before the match: module x: compile failed: HOST-SECRET"
        result = self.refused({"stage": "load", "reason": "module-trap", "class": "fatal", "message": forged, "extra": "HOST-SECRET"})
        self.assertEqual({k: result[k] for k in ("stage", "reason", "class", "message")},
                         {"stage": "load", "reason": "module-trap", "class": "fatal", "message": "the module was stopped before the match: fatal"})
        self.assertNotIn("HOST-SECRET", json.dumps(result))

    def test_a_refusal_of_another_form_crosses_without_its_text(self):
        for fields in ({"message": "HOST-SECRET"}, {"stage": "load", "reason": "module-trap", "class": "HOST-SECRET", "message": "HOST-SECRET"},
                       {"stage": "load", "reason": ["HOST-SECRET"], "class": "fatal"}, {"stage": "load", "reason": "module-trap", "class": ["HOST-SECRET"]},
                       {"stage": "check-module", "message": ["HOST-SECRET"]}, {"stage": "other", "message": "HOST-SECRET"}):
            result = self.refused(fields)
            self.assertEqual((result["stage"], result["reason"], result["message"]), ("load", "unknown", "the module was refused"), fields)
            self.assertNotIn("HOST-SECRET", json.dumps(result))

    def test_check_modules_problems_cross(self):
        result = self.refused({"stage": "check-module", "message": "x: has no stack pointer" + "y" * 3000})
        self.assertEqual(result["message"], ("x: has no stack pointer" + "y" * 3000)[:bk.CHECK_MODULE_LIMIT])
        self.assertNotIn("reason", result)

    def test_a_core_refusal_is_not_cut(self):
        result = self.refused({"message": "the core is not an executable"}, "coregate")
        self.assertEqual(result["message"], "the core is not an executable")

    def test_filter_refuses_symlinks_non_objects_and_big_files(self):
        d = Path(self.tmp.name)
        target = d / "t.json"
        target.write_text("{}")
        (d / "link.json").symlink_to(target)
        (d / "list.json").write_text("[1]")
        (d / "big.json").write_text("{}")
        with mock.patch.object(bk, "MAX_RESULT", 1):
            self.assertIn("error", bk.filter_result(d / "big.json", "i", 0))
        self.assertIn("error", bk.filter_result(d / "link.json", "i", 0))
        self.assertIn("error", bk.filter_result(d / "list.json", "i", 0))
        self.assertIn("error", bk.filter_result(d / "none.json", "i", 0))
        self.assertEqual(bk.filter_result(target, "i", 0)["id"], "i")


ELF_HEADER = b"\x7fELF" + bytes([2, 1, 1, 0]) + bytes(8) + (2).to_bytes(2, "little") + (62).to_bytes(2, "little") + bytes(40)


def elf(kind=2, machine=62, cls=2, data=1):
    head = bytearray(ELF_HEADER)
    head[4], head[5] = cls, data
    head[16:18] = kind.to_bytes(2, "little")
    head[18:20] = machine.to_bytes(2, "little")
    return bytes(head)


class CoreRequestTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.session = bk.prepare(Path(self.tmp.name) / "s")

    def request(self, name, core=ELF_HEADER, wasm=b"\0asm\1\0\0\0", subsystem=None):
        d = self.session / "outbox" / name
        d.mkdir()
        if core is not None:
            (d / "core").write_bytes(core)
        if wasm is not None:
            (d / "module.wasm").write_bytes(wasm)
        if subsystem:
            (d / "subsystem").write_text(subsystem + "\n")
        (d / "ready").write_text("")

    def answer(self, name, core_gate=None):
        bk.process_mailbox(self.session, bk.stub_gate, core_gate)
        return json.loads((self.session / "inbox" / f"{name}.json").read_text())

    def test_good_request_reaches_the_core_gate(self):
        seen = []

        def core_gate(core, wasm, request_id):
            seen.append((core, wasm, request_id))
            return {"gate": "coregate", "id": request_id, "verdict": "equal"}

        self.request("c1")
        self.assertEqual(self.answer("c1", core_gate)["verdict"], "equal")
        self.assertEqual(seen, [(ELF_HEADER, b"\0asm\1\0\0\0", "c1")])

    def test_a_fast_request_asks_the_core_gate_for_the_fast_set_and_the_default_is_full(self):
        calls = []

        def core_gate(core, wasm, request_id, fast=False):
            calls.append((request_id, fast))
            return {"gate": "coregate", "id": request_id, "verdict": "equal"}

        self.request("f1")
        self.request("f2")
        (self.session / "outbox" / "f2" / "fast").write_text("fast\n")
        bk.process_mailbox(self.session, bk.stub_gate, core_gate)
        self.assertEqual(sorted(calls), [("f1", False), ("f2", True)])

    def test_a_bad_fast_file_is_refused_and_a_presentation_request_has_no_fast_set(self):
        def core_gate(*args, **kw):
            self.fail("the core gate ran")

        self.request("f3")
        (self.session / "outbox" / "f3" / "fast").write_text("yes\n")
        self.assertIn("bad fast file", self.answer("f3", core_gate)["error"])
        d = self.session / "outbox" / "f4"
        d.mkdir()
        (d / "module.wasm").write_bytes(b"\0asm\1\0\0\0")
        (d / "presentation").write_text("tier\n")
        (d / "fast").write_text("fast\n")
        (d / "ready").write_text("")
        self.assertIn("no fast set", self.answer("f4", core_gate)["error"])

    def test_a_refused_result_keeps_its_fast_mark(self):
        self.assertIn("fast", bk.REFUSED_KEYS)
        self.assertEqual(bk.oracle_refusal({"verdict": "refused", "fast": True, "stage": "check-module", "message": "m"})["fast"], True)

    def test_unconfigured_core_gate_is_an_error(self):
        self.request("c2")
        self.assertIn("not configured", self.answer("c2")["error"])

    def test_bad_requests_get_an_error_and_never_reach_the_gate(self):
        def core_gate(*args):
            self.fail("the core gate ran")

        self.request("nomodule", wasm=None)
        self.request("badelf", core=b"MZ\0\0")
        self.request("badwasm", wasm=b"nope")
        self.request("both", subsystem="parser")
        self.request("link")
        core = self.session / "outbox" / "link" / "core"
        core.unlink()
        core.symlink_to("/bin/sh")
        for name in ("nomodule", "badelf", "badwasm", "both", "link"):
            self.assertIn("error", self.answer(name, core_gate), name)

    def test_too_large_core_is_refused(self):
        self.request("big")
        with mock.patch.object(bk, "MAX_CORE", 10):
            self.assertIn("too large", self.answer("big")["error"])

    def test_module_request_still_works(self):
        d = self.session / "outbox" / "m1"
        d.mkdir()
        (d / "module.wasm").write_bytes(b"\0asm\1\0\0\0")
        (d / "subsystem").write_text("parser\n")
        (d / "ready").write_text("")
        self.assertEqual(self.answer("m1")["subsystem"], "parser")


class CoreGateTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.session = bk.prepare(Path(self.tmp.name) / "s")
        self.script = Path(self.tmp.name) / "fake_core_gate.py"
        self.script.write_text(
            "import json, sys\nfrom pathlib import Path\n"
            "out = Path(sys.argv[sys.argv.index('--out') + 1])\n"
            "Path(out.parent / 'argv.json').write_text(json.dumps(sys.argv))\n"
            "(out / 'logs').mkdir()\n(out / 'logs' / 'a.txt').write_text('SECRET-LOG')\n"
            "(out / 'result.json').write_text(json.dumps({'verdict': 'differs', 'gate': 'forged', 'id': 'forged'}))\n"
            "print('STDOUT-ONLY')\n"
        )

    def core_gate(self, *args, **kw):
        return bk.make_core_gate(*args, lock=Path(self.tmp.name) / "gate.lock", machines=lambda: [], poll=0.01, **kw)

    def test_only_result_json_crosses_as_coregate(self):
        d = self.session / "outbox" / "c1"
        d.mkdir()
        (d / "core").write_bytes(ELF_HEADER)
        (d / "module.wasm").write_bytes(b"\0asm\1\0\0\0")
        (d / "ready").write_text("")
        gate = self.core_gate(self.session, "/img.smolmachine", [sys.executable, str(self.script)])
        self.assertEqual(bk.process_mailbox(self.session, None, gate), ["c1"])
        self.assertEqual(sorted(p.name for p in (self.session / "inbox").iterdir()), ["c1.json"])
        text = (self.session / "inbox" / "c1.json").read_text()
        result = json.loads(text)
        self.assertEqual((result["verdict"], result["gate"], result["id"]), ("differs", "coregate", "c1"))
        for secret in ("SECRET-LOG", "STDOUT-ONLY"):
            self.assertNotIn(secret, text)
        work = self.session / "gate" / "c1"
        argv = json.loads((work / "argv.json").read_text())
        self.assertEqual(argv[1:], [str(work / "core"), "--module", str(work / "module.wasm"), "--sandbox", "/img.smolmachine", "--out", str(work / "out")])
        self.assertEqual((work / "core").read_bytes(), ELF_HEADER)

    def test_game_dir_is_forwarded_to_the_core_gate(self):
        d = self.session / "outbox" / "c2"
        d.mkdir()
        (d / "core").write_bytes(ELF_HEADER)
        (d / "module.wasm").write_bytes(b"\0asm\1\0\0\0")
        (d / "ready").write_text("")
        gate = self.core_gate(self.session, "/i", [sys.executable, str(self.script)], game_dir="/g/ta")
        bk.process_mailbox(self.session, None, gate)
        argv = json.loads((self.session / "gate" / "c2" / "argv.json").read_text())
        self.assertEqual(argv[-2:], ["--game-dir", "/g/ta"])

    def test_the_core_gate_command_gets_fast_only_when_asked(self):
        gate = self.core_gate(self.session, "/i", [sys.executable, str(self.script)])
        gate(ELF_HEADER, b"\0asm", "g1")
        self.assertNotIn("--fast", json.loads((self.session / "gate" / "g1" / "argv.json").read_text()))
        gate(ELF_HEADER, b"\0asm", "g2", fast=True)
        self.assertEqual(json.loads((self.session / "gate" / "g2" / "argv.json").read_text())[-1], "--fast")

    def test_missing_result_and_timeout_are_errors(self):
        silent = Path(self.tmp.name) / "silent.py"
        silent.write_text("import sys\nsys.exit(3)\n")
        gate = self.core_gate(self.session, "/i", [sys.executable, str(silent)])
        result = gate(ELF_HEADER, b"\0asm", "s1")
        self.assertEqual(result["gate"], "coregate")
        self.assertIn("no usable result", result["error"])
        sleeper = Path(self.tmp.name) / "sleep.py"
        sleeper.write_text("import time\ntime.sleep(30)\n")
        gate = self.core_gate(self.session, "/i", [sys.executable, str(sleeper)], timeout=1)
        self.assertIn("timed out", gate(ELF_HEADER, b"\0asm", "s2")["error"])

    def test_core_image_option_is_parsed(self):
        with mock.patch.object(bk, "one_pass", return_value=[]) as one_pass:
            with contextlib.redirect_stdout(io.StringIO()):
                bk.main(["once", "--session", str(self.session), "--no-push", "--core-image", "/i.smolmachine"])
                bk.main(["once", "--session", str(self.session), "--no-push"])
        self.assertIsNotNone(one_pass.call_args_list[0].args[3])
        self.assertIsNone(one_pass.call_args_list[1].args[3])


class FakeMachineList:
    """A runner that answers `smolvm machine ls --json` with the next of `listings` (the last one repeats), and records
    whether `lock` was held by someone else at each call."""

    def __init__(self, listings, lock, extra=None):
        self.listings = list(listings)
        self.lock = lock
        self.extra = extra
        self.calls = 0
        self.held = []

    def __call__(self, argv, **kw):
        assert argv[1:] == ["machine", "ls", "--json"], argv
        fd = os.open(self.lock, os.O_RDONLY | os.O_CREAT)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            fcntl.flock(fd, fcntl.LOCK_UN)
            self.held.append(False)
        except BlockingIOError:
            self.held.append(True)
        finally:
            os.close(fd)
        listing = list(self.listings[min(self.calls, len(self.listings) - 1)])
        self.calls += 1
        if self.extra:
            listing += self.extra()
        return subprocess.CompletedProcess(argv, 0, json.dumps(listing), "")


class MachineCountTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.session = bk.prepare(Path(self.tmp.name) / "s")
        self.lock = Path(self.tmp.name) / "locks" / "sandbox-gate.lock"

    def lock_is_free(self):
        self.lock.parent.mkdir(exist_ok=True)
        fd = os.open(self.lock, os.O_RDONLY | os.O_CREAT)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return True
        except BlockingIOError:
            return False
        finally:
            os.close(fd)

    def gate(self, script_text, machines, **kw):
        script = Path(self.tmp.name) / "gate.py"
        script.write_text(script_text)
        return bk.make_core_gate(self.session, "/i", [sys.executable, str(script)], lock=self.lock, machines=machines,
                                 poll=0.01, **kw)

    def test_stopped_machines_are_not_counted_and_a_bad_list_is_none(self):
        def runner(stdout):
            return lambda argv, **kw: subprocess.CompletedProcess(argv, 0, stdout, "")

        listing = json.dumps([{"name": "cr-1", "state": "running"}, {"name": "cr-2", "state": "stopped"},
                              {"name": "core-3-ab", "state": "starting"}])
        self.assertEqual(bk.machines_up(runner=runner(listing)), ["cr-1", "core-3-ab"])
        self.assertEqual(bk.machines_up(runner=runner("[]")), [])
        for bad in ("", "not json", "{}", '[{"state": "running"}]', "[1]"):
            self.assertIsNone(bk.machines_up(runner=runner(bad)), bad)

        def missing(argv, **kw):
            raise FileNotFoundError(argv[0])

        self.assertIsNone(bk.machines_up(runner=missing))

    def test_a_request_waits_while_two_machines_run_and_starts_when_one_stops(self):
        work = self.session / "gate" / "w1"
        script = (
            "import fcntl, json, os, sys, time\nfrom pathlib import Path\n"
            "out = Path(sys.argv[sys.argv.index('--out') + 1])\n"
            f"fd = os.open({str(self.lock)!r}, os.O_RDONLY)\n"
            "def free():\n"
            "    try:\n        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)\n    except BlockingIOError:\n        return False\n"
            "    fcntl.flock(fd, fcntl.LOCK_UN)\n    return True\n"
            "(out.parent / 'busy-at-start').write_text(str(not free()))\n"
            "(out.parent / 'pid').write_text(str(os.getpid()))\n"
            "for _ in range(1000):\n    if free():\n        break\n    time.sleep(0.01)\nelse:\n    sys.exit(5)\n"
            "(out / 'result.json').write_text(json.dumps({'verdict': 'equal'}))\n"
        )
        two = [{"name": "cr-1", "state": "running"}, {"name": "core-77-aa", "state": "running"}]
        one = [{"name": "cr-1", "state": "running"}, {"name": "core-77-aa", "state": "stopped"}]
        started_at = []

        def own_machine():
            pid = work / "pid"
            if not pid.exists():
                return []
            started_at.append(fake.calls)
            return [{"name": f"core-{pid.read_text()}-ab", "state": "running"}]

        fake = FakeMachineList([two, two, one], self.lock, own_machine)
        result = self.gate(script, lambda: bk.machines_up(runner=fake))(ELF_HEADER, b"\0asm", "w1")
        self.assertEqual(result["verdict"], "equal")
        self.assertGreaterEqual(min(started_at), 4)
        self.assertTrue(all(fake.held))
        self.assertEqual((work / "busy-at-start").read_text(), "True")
        self.assertTrue(self.lock_is_free())
        text = (self.session / "broker.log").read_text()
        self.assertEqual(text.count("gate request w1 waits: 2 machines run (core-77-aa, cr-1)"), 1)
        self.assertIn("gate request w1 starts its machine beside 1 running", text)

    def test_the_lock_is_released_when_the_gate_exits_without_a_machine(self):
        result = self.gate("import sys\nsys.exit(3)\n", lambda: ["cr-1"])(ELF_HEADER, b"\0asm", "x1")
        self.assertIn("no usable result", result["error"])
        self.assertTrue(self.lock_is_free())

    def test_an_unreadable_machine_list_is_an_error_and_starts_nothing(self):
        marker = Path(self.tmp.name) / "ran"
        result = self.gate(f"open({str(marker)!r}, 'w')\n", lambda: None)(ELF_HEADER, b"\0asm", "u1")
        self.assertEqual(result, {"gate": "coregate", "id": "u1", "error": bk.NO_MACHINE_LIST})
        self.assertFalse(marker.exists())
        self.assertTrue(self.lock_is_free())

    def test_waiting_for_the_machine_ends_at_the_deadline(self):
        class Running:
            pid = 9

            def poll(self):
                return None

        ticks = iter(range(100))
        self.assertFalse(bk.wait_until_up(Running(), lambda: ["core-99-ab"], 3, sleep=lambda s: None, clock=lambda: next(ticks)))
        self.assertTrue(bk.wait_until_up(Running(), lambda: ["core-9-ab"], float("inf"), sleep=lambda s: None))


class SessionStartLockTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.lock = Path(self.tmp.name) / "locks" / "sandbox-gate.lock"
        self.lock.parent.mkdir()
        self.calls = []
        self.started = False

    def lock_is_free(self):
        fd = os.open(self.lock, os.O_RDONLY | os.O_CREAT)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return True
        except BlockingIOError:
            return False
        finally:
            os.close(fd)

    def runner(self, create_code=0, start_code=0):
        def run(argv, **kw):
            verb = "create" if "create" in argv else argv[2]
            self.calls.append((verb, not self.lock_is_free()))
            code = create_code if verb == "create" else start_code
            if verb == "start" and not code:
                self.started = True
            return subprocess.CompletedProcess(argv, code, "", "")
        return run

    def own_machine(self):
        return [{"name": "cr-42", "state": "running"}] if self.started else []

    def start(self, listings, runner=None, on_created=lambda: None, **kw):
        fake = FakeMachineList(listings, self.lock, self.own_machine)
        out = io.StringIO()
        ln.start_machine("cr-42", ["smolvm", "machine", "create", "--name", "cr-42"], on_created, lock=self.lock,
                         machines=lambda: bk.machines_up(runner=fake), runner=runner or self.runner(),
                         network_off=lambda name: self.calls.append(("no-net", not self.lock_is_free())), poll=0,
                         sleep=lambda s: None, out=out, **kw)
        return fake, out.getvalue()

    def test_a_session_waits_while_a_core_gate_runs_and_holds_the_lock_until_its_machine_is_up(self):
        gate = [{"name": "core-77-aa", "state": "running"}, {"name": "cr-9", "state": "stopped"}]
        done = [{"name": "core-77-aa", "state": "stopped"}, {"name": "cr-9", "state": "stopped"}]
        created = []
        fake, out = self.start([gate, gate, done], on_created=lambda: created.append(not self.lock_is_free()))
        self.assertEqual([verb for verb, _ in self.calls], ["create", "no-net", "start"])
        self.assertTrue(all(held for _, held in self.calls))
        self.assertEqual(created, [True])
        self.assertEqual(fake.calls, 4)
        self.assertTrue(all(fake.held))
        self.assertTrue(self.lock_is_free())
        self.assertEqual(out.count("launch: waits: 1 machines run (core-77-aa)"), 1)
        self.assertIn("launch: starts cr-42 beside 0 machines running", out)

    def test_other_machines_do_not_hold_a_session_back(self):
        fake, out = self.start([[{"name": "cr-9", "state": "running"}, {"name": "core-1-ab", "state": "stopped"}]])
        self.assertEqual(fake.calls, 2)
        self.assertNotIn("waits", out)
        self.assertIn("launch: starts cr-42 beside 1 machines running", out)

    def test_an_unreadable_machine_list_refuses_before_any_machine_exists(self):
        with self.assertRaises(ln.Refusal) as err:
            ln.start_machine("cr-42", ["create"], lock=self.lock, machines=lambda: None, runner=self.runner(),
                             network_off=lambda name: None, sleep=lambda s: None, out=io.StringIO())
        self.assertEqual(str(err.exception), bk.NO_MACHINE_LIST)
        self.assertEqual(self.calls, [])
        self.assertTrue(self.lock_is_free())

    def test_a_failed_create_or_start_releases_the_lock(self):
        created = []
        with self.assertRaisesRegex(RuntimeError, "create failed"):
            self.start([[]], runner=self.runner(create_code=1), on_created=lambda: created.append(1))
        self.assertEqual(created, [])
        self.assertTrue(self.lock_is_free())
        with self.assertRaisesRegex(RuntimeError, "start failed"):
            self.start([[]], runner=self.runner(start_code=1), on_created=lambda: created.append(1))
        self.assertEqual(created, [1])
        self.assertTrue(self.lock_is_free())

    def test_a_machine_never_listed_fails_at_the_deadline(self):
        ticks = iter(range(100))
        with self.assertRaisesRegex(RuntimeError, "cr-42 is not listed as running 3s after its start"):
            ln.start_machine("cr-42", ["create"], lock=self.lock, machines=lambda: ["cr-9"], runner=self.runner(),
                             network_off=lambda name: None, sleep=lambda s: None, clock=lambda: next(ticks), timeout=3,
                             out=io.StringIO())
        self.assertTrue(self.lock_is_free())


class FakeSmolvm:
    """A runner that records the smolvm argv it is given and answers machine ls from `network`."""

    def __init__(self, network=False, create_code=0):
        self.calls = []
        self.network = network
        self.create_code = create_code

    def __call__(self, argv, **kw):
        self.calls.append(list(argv))
        verbs = argv[1:3]
        out = ""
        if verbs == ["machine", "ls"]:
            name = next(c[c.index("--name") + 1] for c in self.calls if c[1:3] == ["machine", "create"])
            out = json.dumps([{"name": name, "network": self.network}])
        code = self.create_code if verbs == ["machine", "create"] else 0
        return subprocess.CompletedProcess(argv, code, out, "")

    def verbs(self):
        return [" ".join(c[1:3]) for c in self.calls]


class CoreSandboxTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name).resolve()
        self.share = self.dir / "share"
        self.share.mkdir()
        self.image = self.dir / "img.smolmachine"
        self.image.write_text("x")

    def test_argv_has_one_mount_and_no_network(self):
        fake = FakeSmolvm()
        with cs.Sandbox(self.image, self.share, Path("/s/smolvm"), fake) as box:
            self.assertEqual(box.prefix()[:3], ["/s/smolvm", "machine", "exec"])
            self.assertEqual(box.prefix()[3:5], ["--name", box.name])
            self.assertEqual(box.prefix()[-1], "--")
            self.assertEqual(fake.verbs(), ["machine create", "machine update", "machine ls", "machine start"])
        create = fake.calls[0]
        mounts = [create[i + 1] for i, a in enumerate(create) if a == "-v"]
        self.assertEqual(mounts, [f"{self.share}:{self.share}"])
        for flag in cs.NET_FLAGS + cs.GRANT_FLAGS:
            self.assertNotIn(flag, create)
        self.assertEqual(create[create.index("--from") + 1], str(self.image))
        self.assertIn("--no-net", fake.calls[1])
        self.assertEqual(fake.verbs()[-2:], ["machine stop", "machine delete"])
        self.assertIn("--force", fake.calls[-1])

    def test_machine_is_deleted_when_the_body_raises(self):
        fake = FakeSmolvm()
        with self.assertRaises(RuntimeError):
            with cs.Sandbox(self.image, self.share, runner=fake):
                raise RuntimeError("boom")
        self.assertEqual(fake.verbs()[-1], "machine delete")

    def test_remaining_network_is_refused_and_cleaned_up(self):
        fake = FakeSmolvm(network=True)
        with self.assertRaises(cs.SandboxRefused):
            with cs.Sandbox(self.image, self.share, runner=fake):
                self.fail("entered")
        self.assertNotIn("machine start", fake.verbs())
        self.assertEqual(fake.verbs()[-1], "machine delete")

    def test_failed_create_is_refused(self):
        fake = FakeSmolvm(create_code=1)
        with self.assertRaises(cs.SandboxRefused):
            cs.Sandbox(self.image, self.share, runner=fake).__enter__()

    def test_shares_that_are_or_hold_the_repository_are_refused(self):
        repo = ln.REPO
        for bad in (repo, repo / "tools", repo.parent, Path.home(), Path.home() / ".ssh", self.dir / "missing"):
            fake = FakeSmolvm()
            with self.assertRaises(cs.SandboxRefused, msg=str(bad)):
                cs.Sandbox(self.image, bad, runner=fake).__enter__()
            self.assertEqual(fake.calls, [], str(bad))

    def test_share_under_build_scratch_of_the_repository_passes(self):
        scratch = ln.REPO / "build" / "scratch" / "test-coresandbox"
        scratch.mkdir(parents=True, exist_ok=True)
        self.addCleanup(shutil.rmtree, scratch, True)
        with cs.Sandbox(self.image, scratch, runner=FakeSmolvm()):
            pass

    def test_a_missing_image_is_refused(self):
        with self.assertRaises(cs.SandboxRefused):
            cs.Sandbox(self.dir / "none", self.share, runner=FakeSmolvm()).__enter__()

    def test_check_argv_refuses_other_mounts_and_network_flags(self):
        good = cs.create_argv("n", "/i", "/s")
        cs.check_argv(good, "/s")
        for extra in (["--net"], ["--allow-host", "x"], ["-v", "/etc:/etc"], ["--mount-socket", "/a:/b"], ["--ssh-agent"]):
            with self.assertRaises(cs.SandboxRefused, msg=str(extra)):
                cs.check_argv(good + extra, "/s")
        with self.assertRaises(cs.SandboxRefused):
            cs.check_argv(good[:-2], "/s")


class CoreGameMountTests(unittest.TestCase):
    """The raster group's game directory: one more mount, read-only, checked apart."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name).resolve()
        self.share = self.dir / "share"
        self.share.mkdir()
        self.game = self.dir / "game"
        self.game.mkdir()
        self.image = self.dir / "img.smolmachine"
        self.image.write_text("x")

    def test_game_is_mounted_read_only_at_its_own_path_and_nothing_else(self):
        fake = FakeSmolvm()
        with cs.Sandbox(self.image, self.share, runner=fake, game_dir=self.game) as box:
            self.assertEqual(box.game_dir, self.game)
            self.assertEqual(box.core_game_dir, Path("/game"))
        create = fake.calls[0]
        mounts = [create[i + 1] for i, a in enumerate(create) if a == "-v"]
        self.assertEqual(mounts, [f"{self.share}:{self.share}", f"{self.game}:/game:ro"])

    def test_a_game_path_with_a_space_is_mounted_at_the_fixed_guest_path(self):
        spaced = self.dir / "Total Annihilation"
        spaced.mkdir()
        fake = FakeSmolvm()
        with cs.Sandbox(self.image, self.share, runner=fake, game_dir=spaced) as box:
            self.assertEqual(box.core_game_dir, Path("/game"))
        create = fake.calls[0]
        self.assertIn(f"{spaced}:/game:ro", create)
        self.assertNotIn(f"{spaced}:{spaced}:ro", create)
        cs.check_argv(create, str(self.share), spaced)

    def test_without_a_game_dir_there_is_one_mount(self):
        argv = cs.create_argv("n", "/i", "/s")
        self.assertEqual([a for a in argv if a == "-v"], ["-v"])
        with self.assertRaises(cs.SandboxRefused):
            cs.check_argv(cs.create_argv("n", "/i", "/s", game_dir="/g"), "/s")

    def test_check_argv_wants_the_game_mount_read_only(self):
        good = cs.create_argv("n", "/i", "/s", game_dir="/g")
        cs.check_argv(good, "/s", "/g")
        rw = [a.removesuffix(":ro") for a in good]
        for bad in (rw, good + ["-v", "/etc:/etc:ro"], good[:-2]):
            with self.assertRaises(cs.SandboxRefused):
                cs.check_argv(bad, "/s", "/g")

    def test_refused_game_directories(self):
        home = Path.home()
        inside = self.share / "game"
        inside.mkdir()
        file = self.dir / "file"
        file.write_text("x")
        colon = self.dir / "a:b"
        colon.mkdir()
        for bad in (ln.REPO, ln.REPO / "tools", ln.REPO.parent, home, home / ".ssh", home / ".config" / "bt-cleanroom",
                    self.dir, self.share, inside, file, colon, self.dir / "missing"):
            fake = FakeSmolvm()
            with self.assertRaises(cs.SandboxRefused, msg=str(bad)):
                cs.Sandbox(self.image, self.share, runner=fake, game_dir=bad).__enter__()
            self.assertEqual(fake.calls, [], str(bad))

    def test_the_game_dir_may_be_the_ta_directory_but_not_hold_it(self):
        home = Path.home()
        check = cs.Sandbox(self.image, self.share, runner=FakeSmolvm(), game_dir=home / ".ta")
        with mock.patch.object(Path, "is_dir", return_value=True), mock.patch.object(Path, "resolve", lambda self_: self_):
            self.assertEqual(check.check_game(self.share), home / ".ta")
            with self.assertRaises(cs.SandboxRefused):
                cs.Sandbox(self.image, self.share, runner=FakeSmolvm(), game_dir=home).check_game(self.share)


class CoreExecutableTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def check(self, data):
        path = Path(self.tmp.name) / "f"
        path.write_bytes(data)
        return cs.is_core_executable(path)

    def test_x86_64_elf_executables_pass(self):
        self.assertIsNone(self.check(elf(kind=2)))
        self.assertIsNone(self.check(elf(kind=3)))

    def test_everything_else_gives_a_reason(self):
        for data in (elf(machine=183), elf(cls=1), elf(data=2), elf(kind=1), elf(kind=4), b"\x7fELF", b"MZ" + bytes(40), b""):
            self.assertIsInstance(self.check(data), str, data[:24])
        self.assertIsInstance(cs.is_core_executable(Path(self.tmp.name) / "missing"), str)


class BranchRuleTests(unittest.TestCase):
    def test_accepted_and_refused_names(self):
        for ok in ("impl/a", "impl/wind-meteors", "impl/a/b.c_d", "impl/0x/y-1", "impl/v1.2"):
            self.assertTrue(bk.branch_allowed(f"refs/heads/{ok}"), ok)
        for bad in ("main", "impl", "impl/", "impl//a", "impl/-x", "impl/a/-x", "impl/A", "impl/a b", "impl/a..b", "impl/a.lock",
                    "impl/a.", "impl/.a", "impl/a/", "impl/../main", "other/a", "-x", "impl/a@{1}", "impl/a~1", "impl/a:b"):
            self.assertFalse(bk.branch_allowed(f"refs/heads/{bad}"), bad)
        for bad in ("refs/tags/impl/a", "refs/heads/main", "refs/remotes/impl/a", "impl/a", "refs/heads/impl/" + "a" * 200):
            self.assertFalse(bk.branch_allowed(bad), bad)


class PushHandler(http.server.BaseHTTPRequestHandler):
    requests = []
    status = 201
    body = b""
    open_pulls = [{"number": 7}]

    def do_POST(self):
        body = self.rfile.read(int(self.headers["Content-Length"]))
        PushHandler.requests.append((self.path, self.headers["Authorization"], json.loads(body)))
        self.send_response(PushHandler.status)
        self.end_headers()
        self.wfile.write(PushHandler.body or json.dumps({"html_url": "https://example.invalid/pull/1"}).encode())

    def do_GET(self):
        PushHandler.requests.append((self.path, self.headers["Authorization"], None))
        self.send_response(200)
        self.end_headers()
        self.wfile.write(json.dumps(PushHandler.open_pulls).encode())

    def do_PATCH(self):
        body = self.rfile.read(int(self.headers["Content-Length"]))
        PushHandler.requests.append((self.path, self.headers["Authorization"], json.loads(body)))
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"{}")

    def log_message(self, *args):
        pass


@unittest.skipUnless(shutil.which("git"), "needs git")
class PushTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        self.session = bk.prepare(self.dir / "s")
        self.bare = self.session / "bare" / bk.REPO_NAME
        self.remote = self.dir / "remote.git"
        subprocess.run(["git", "init", "-q", "--bare", str(self.remote)], check=True)
        self.token = make_secret(self.dir, "btm-token", FAKE_TOKEN + "\n")
        self.wasm_dir = self.dir / "wasm"
        self.wasm_dir.mkdir()
        (self.session / bk.MANIFEST_NAME).write_text(hashlib.sha256(b"canary").hexdigest() + "  src/canary.cpp\n")
        PushHandler.requests = []
        PushHandler.open_pulls = [{"number": 7}]
        PushHandler.status = 201
        self.server = http.server.HTTPServer(("127.0.0.1", 0), PushHandler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        PushHandler.body = b""
        self.api = f"http://127.0.0.1:{self.server.server_port}"
        self.work = self.dir / "work"
        subprocess.run(["git", "init", "-q", "-b", "main", str(self.work)], check=True)
        env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
               "GIT_COMMITTER_EMAIL": "t@t", "GIT_CONFIG_GLOBAL": "/dev/null"}
        (self.work / "f").write_text("x")
        subprocess.run(["git", "-C", str(self.work), "add", "f"], check=True, env=env)
        subprocess.run(["git", "-C", str(self.work), "commit", "-qm", "one"], check=True, env=env)

    def bundle(self, *branches):
        for b in branches:
            if b != "main" and subprocess.run(["git", "-C", str(self.work), "rev-parse", "-q", "--verify", b], capture_output=True).returncode:
                subprocess.run(["git", "-C", str(self.work), "branch", b, "main"], check=True)
        subprocess.run(["git", "-C", str(self.work), "bundle", "create", "-q", str(self.session / "outbox" / bk.BUNDLE_NAME), *branches], check=True)
        (self.session / bk.STATE_NAME).unlink(missing_ok=True)

    def remote_refs(self):
        out = subprocess.run(["git", "--git-dir", str(self.remote), "for-each-ref", "--format=%(refname)"], capture_output=True, text=True).stdout
        return out.split()

    def push(self, token_file=None):
        bk.push_branches(self.session, token_file or self.token, str(self.remote), "ozgb/btm", self.api, wasm_dirs=[self.wasm_dir])

    def commit_file(self, branch, name, content):
        env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
               "GIT_COMMITTER_EMAIL": "t@t", "GIT_CONFIG_GLOBAL": "/dev/null"}
        subprocess.run(["git", "-C", str(self.work), "checkout", "-q", "-B", branch, "main"], check=True)
        self.write_commit(name, content, env)
        subprocess.run(["git", "-C", str(self.work), "checkout", "-q", "main"], check=True)

    def write_commit(self, name, content, env):
        (self.work / name).parent.mkdir(parents=True, exist_ok=True)
        (self.work / name).write_bytes(content)
        subprocess.run(["git", "-C", str(self.work), "add", name], check=True, env=env)
        subprocess.run(["git", "-C", str(self.work), "commit", "-qm", "two"], check=True, env=env)

    def add_commit(self, branch, name, content):
        env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
               "GIT_COMMITTER_EMAIL": "t@t", "GIT_CONFIG_GLOBAL": "/dev/null"}
        subprocess.run(["git", "-C", str(self.work), "checkout", "-q", branch], check=True)
        self.write_commit(name, content, env)
        subprocess.run(["git", "-C", str(self.work), "checkout", "-q", "main"], check=True)

    def head(self, branch):
        return subprocess.run(["git", "-C", str(self.work), "rev-parse", branch], capture_output=True, text=True).stdout.strip()

    def push_and_sync(self, *branches):
        self.bundle(*branches)
        bk.sync_refs(self.session)
        self.push()

    def refused(self, branch, content_name="f.txt", content=b"y"):
        self.commit_file(branch, content_name, content)
        self.bundle(branch)
        bk.sync_refs(self.session)
        self.push()
        self.assertEqual(self.remote_refs(), [])
        self.assertEqual(PushHandler.requests, [])
        self.assertNotIn("refs/heads/" + branch, json.loads((self.session / bk.PUSH_STATE).read_text())["pushed"])
        log = (self.session / "broker.log").read_text()
        self.assertIn(f"push refused for refs/heads/{branch}", log)
        self.assertNotIn(content.decode(errors="replace") + "\n", log)
        return log

    def test_wasm_path_is_refused_whatever_the_case(self):
        log = self.refused("impl/w", "Mod.WASM", b"not even wasm")
        self.assertIn("Mod.WASM", log)

    def test_manifest_content_is_refused(self):
        secret = b"secret source text"
        (self.session / bk.MANIFEST_NAME).write_text(hashlib.sha256(secret).hexdigest() + "  src/x.cpp\n")
        log = self.refused("impl/m", "innocent.txt", secret)
        self.assertIn("innocent.txt", log)
        self.assertNotIn("src/x.cpp", log)

    def test_build_wasm_content_is_refused(self):
        (self.wasm_dir / "sub").mkdir(parents=True)
        (self.wasm_dir / "sub" / "m.wasm").write_bytes(b"\0asm\1\0\0\0module")
        self.refused("impl/b", "renamed.bin", b"\0asm\1\0\0\0module")

    def test_refused_commit_is_logged_once_and_told_to_the_inbox(self):
        self.refused("impl/w", "mod.wasm", b"1")
        for _ in range(3):
            self.push()
        log = (self.session / "broker.log").read_text()
        self.assertEqual(log.count("push refused for refs/heads/impl/w"), 1)
        commit = subprocess.run(["git", "-C", str(self.work), "rev-parse", "impl/w"], capture_output=True, text=True).stdout.strip()
        told = json.loads((self.session / "inbox" / "push.json").read_text())
        self.assertEqual(told, {"refused": [{"commit": commit, "path": "mod.wasm", "reason": "is a .wasm file"}]})

    def test_new_commit_after_a_refusal_is_pushed_and_the_old_one_not_retried(self):
        self.refused("impl/w", "mod.wasm", b"1")
        self.commit_file("impl/x", "notes.txt", b"fine")
        self.bundle("impl/w", "impl/x")
        bk.sync_refs(self.session)
        self.push()
        self.assertEqual(self.remote_refs(), ["refs/heads/impl/x"])
        self.assertEqual((self.session / "broker.log").read_text().count("push refused for refs/heads/impl/w"), 1)

    def test_content_in_an_earlier_commit_is_refused(self):
        self.commit_file("impl/h", "a.wasm", b"1")
        subprocess.run(["git", "-C", str(self.work), "checkout", "-q", "impl/h"], check=True)
        env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
               "GIT_COMMITTER_EMAIL": "t@t", "GIT_CONFIG_GLOBAL": "/dev/null"}
        subprocess.run(["git", "-C", str(self.work), "rm", "-q", "a.wasm"], check=True, env=env)
        subprocess.run(["git", "-C", str(self.work), "commit", "-qm", "gone"], check=True, env=env)
        subprocess.run(["git", "-C", str(self.work), "checkout", "-q", "main"], check=True)
        self.bundle("impl/h")
        bk.sync_refs(self.session)
        self.push()
        self.assertEqual(self.remote_refs(), [])

    def test_missing_manifest_refuses(self):
        (self.session / bk.MANIFEST_NAME).unlink()
        self.bundle("impl/ok")
        bk.sync_refs(self.session)
        self.push()
        self.assertEqual(self.remote_refs(), [])
        self.assertIn("push refused for refs/heads/impl/ok", (self.session / "broker.log").read_text())

    def test_clean_branch_with_a_commit_still_pushes(self):
        self.commit_file("impl/clean", "notes.txt", b"fine")
        self.bundle("impl/clean")
        bk.sync_refs(self.session)
        self.push()
        self.assertEqual(self.remote_refs(), ["refs/heads/impl/clean"])

    def test_only_impl_branches_reach_the_bare_repository(self):
        self.bundle("main", "impl/ok", "impl/a/b", "other")
        subprocess.run(["git", "-C", str(self.work), "tag", "v1"], check=True)
        bk.sync_refs(self.session)
        refs = subprocess.run(["git", "--git-dir", str(self.bare), "for-each-ref", "--format=%(refname)"], capture_output=True, text=True).stdout.split()
        self.assertEqual(sorted(refs), ["refs/heads/impl/a/b", "refs/heads/impl/ok"])
        log = (self.session / "broker.log").read_text()
        self.assertIn("refs/heads/main", log)
        self.assertIn("refs/heads/other", log)

    def test_push_publishes_branches_and_opens_one_pull_request_each(self):
        self.bundle("impl/ok", "impl/two")
        bk.sync_refs(self.session)
        self.push()
        self.assertEqual(sorted(self.remote_refs()), ["refs/heads/impl/ok", "refs/heads/impl/two"])
        self.assertEqual(len(PushHandler.requests), 2)
        path, auth, body = PushHandler.requests[0]
        self.assertEqual(path, "/repos/ozgb/btm/pulls")
        self.assertEqual(auth, f"Bearer {FAKE_TOKEN}")
        self.assertEqual((body["base"], body["head"]), ("main", "impl/ok"))
        self.push()
        self.assertEqual(len(PushHandler.requests), 2)

    def test_other_422_is_retried(self):
        PushHandler.status = 422
        PushHandler.body = json.dumps({"message": "Validation Failed", "errors": [{"message": "Head sha can't be blank"}]}).encode()
        self.bundle("impl/ok")
        bk.sync_refs(self.session)
        self.push()
        self.assertEqual(json.loads((self.session / bk.PUSH_STATE).read_text())["pr"], {})
        self.assertIn("pull request for impl/ok failed", (self.session / "broker.log").read_text())
        PushHandler.status = 201
        PushHandler.body = b""
        self.push()
        self.assertEqual(len(PushHandler.requests), 2)
        self.assertIn("refs/heads/impl/ok", json.loads((self.session / bk.PUSH_STATE).read_text())["pr"])

    def test_existing_pull_request_is_not_an_error(self):
        PushHandler.status = 422
        PushHandler.body = json.dumps({"errors": [{"message": "A pull request already exists for ozgb:impl/ok."}]}).encode()
        self.bundle("impl/ok")
        bk.sync_refs(self.session)
        self.push()
        self.assertIn("exists", json.loads((self.session / bk.PUSH_STATE).read_text())["pr"]["refs/heads/impl/ok"])

    def test_a_branch_without_nonconformant_keeps_the_fixed_body_and_is_never_updated(self):
        self.commit_file("impl/plain", "notes.txt", b"fine")
        self.push_and_sync("impl/plain")
        self.assertEqual([(r[0], r[2]["body"]) for r in PushHandler.requests], [("/repos/ozgb/btm/pulls", bk.PR_OPENED_BODY)])
        self.add_commit("impl/plain", "more.txt", b"more")
        self.push_and_sync("impl/plain")
        self.assertEqual([r[0] for r in PushHandler.requests[1:]], ["/repos/ozgb/btm/pulls?state=open&head=ozgb:impl%2Fplain"])

    def test_nonconformant_at_the_module_root_becomes_the_body(self):
        text = "# Flags\n\n- rounded toward zero, the spec says nothing\n\n  <b>raw</b> \u00e9 text\n"
        self.commit_file("impl/engine-core", "core/NONCONFORMANT.md", text.encode())
        self.push_and_sync("impl/engine-core")
        (path, auth, body), = PushHandler.requests
        self.assertEqual(path, "/repos/ozgb/btm/pulls")
        sha = self.head("impl/engine-core")[:12]
        self.assertEqual(body["body"], f"{bk.PR_OPENED_BODY}\n\n## Decisions that may not conform (from NONCONFORMANT.md at {sha})\n\n{text}")

    def test_every_engine_branch_reads_core(self):
        for branch in ("impl/engine-core", "impl/engine-play"):
            with self.subTest(branch):
                PushHandler.requests = []
                self.commit_file(branch, "core/NONCONFORMANT.md", b"core text")
                self.push_and_sync(branch)
                self.assertEqual(PushHandler.requests[0][2]["body"].rpartition("\n\n")[2], "core text")
        self.assertEqual(bk.nonconformant_paths("impl/engine-play"), ["core/NONCONFORMANT.md", "NONCONFORMANT.md"])
        self.assertEqual(bk.nonconformant_paths("impl/wind-meteors"), ["wind-meteors/NONCONFORMANT.md", "NONCONFORMANT.md"])

    def test_nonconformant_at_the_repository_root_is_used_and_the_module_root_wins(self):
        self.commit_file("impl/wind-meteors", "NONCONFORMANT.md", b"root text")
        self.push_and_sync("impl/wind-meteors")
        self.assertTrue(PushHandler.requests[0][2]["body"].endswith("\n\nroot text"))
        self.add_commit("impl/wind-meteors", "wind-meteors/NONCONFORMANT.md", b"module text")
        self.push_and_sync("impl/wind-meteors")
        self.assertEqual(PushHandler.requests[-1][2]["body"].rpartition("\n\n")[2], "module text")

    def test_a_later_push_updates_the_body_of_the_open_pull_request(self):
        self.commit_file("impl/ok", "ok/NONCONFORMANT.md", b"first")
        self.push_and_sync("impl/ok")
        self.assertEqual(len(PushHandler.requests), 1)
        self.add_commit("impl/ok", "ok/NONCONFORMANT.md", b"second")
        self.push_and_sync("impl/ok")
        self.assertEqual([(r[0], r[2] is None) for r in PushHandler.requests[1:]], [
            ("/repos/ozgb/btm/pulls?state=open&head=ozgb:impl%2Fok", True),
            ("/repos/ozgb/btm/pulls/7", False),
        ])
        patched = PushHandler.requests[2]
        self.assertEqual(patched[1], f"Bearer {FAKE_TOKEN}")
        self.assertEqual(patched[2]["body"], bk.pull_request_body("second", self.head("impl/ok")))
        self.push()
        self.assertEqual(len(PushHandler.requests), 3)

    def test_an_existing_pull_request_has_its_body_updated(self):
        PushHandler.status = 422
        PushHandler.body = json.dumps({"errors": [{"message": "A pull request already exists for ozgb:impl/ok."}]}).encode()
        self.commit_file("impl/ok", "NONCONFORMANT.md", b"decisions")
        self.push_and_sync("impl/ok")
        self.assertEqual([r[0] for r in PushHandler.requests], [
            "/repos/ozgb/btm/pulls", "/repos/ozgb/btm/pulls?state=open&head=ozgb:impl%2Fok", "/repos/ozgb/btm/pulls/7"])
        self.assertEqual(PushHandler.requests[2][2]["body"], bk.pull_request_body("decisions", self.head("impl/ok")))
        state = json.loads((self.session / bk.PUSH_STATE).read_text())
        self.assertEqual(state["pr"]["refs/heads/impl/ok"], "exists")
        self.assertEqual(state["body"]["refs/heads/impl/ok"], self.head("impl/ok"))

    def test_a_failed_body_update_is_retried_without_a_second_pull_request(self):
        PushHandler.status = 422
        PushHandler.body = json.dumps({"errors": [{"message": "A pull request already exists for ozgb:impl/ok."}]}).encode()
        PushHandler.open_pulls = []
        self.commit_file("impl/ok", "NONCONFORMANT.md", b"decisions")
        self.push_and_sync("impl/ok")
        self.assertEqual(len(PushHandler.requests), 2)
        self.assertIn("has no open pull request to update", (self.session / "broker.log").read_text())
        self.push()
        self.assertEqual(len(PushHandler.requests), 2)

    def test_a_push_after_the_pull_request_merged_opens_a_new_one_with_the_body(self):
        self.commit_file("impl/ok", "ok/NONCONFORMANT.md", b"first")
        self.push_and_sync("impl/ok")
        PushHandler.open_pulls = []
        PushHandler.requests = []
        self.add_commit("impl/ok", "ok/NONCONFORMANT.md", b"second")
        self.push_and_sync("impl/ok")
        self.assertEqual([r[0] for r in PushHandler.requests], [
            "/repos/ozgb/btm/pulls?state=open&head=ozgb:impl%2Fok", "/repos/ozgb/btm/pulls"])
        self.assertEqual(PushHandler.requests[1][2]["body"], bk.pull_request_body("second", self.head("impl/ok")))
        state = json.loads((self.session / bk.PUSH_STATE).read_text())
        self.assertEqual(state["pr"]["refs/heads/impl/ok"], "https://example.invalid/pull/1")
        self.assertEqual(state["body"]["refs/heads/impl/ok"], self.head("impl/ok"))

    def test_a_push_after_the_pull_request_merged_opens_a_new_one_without_a_file(self):
        self.commit_file("impl/plain", "notes.txt", b"fine")
        self.push_and_sync("impl/plain")
        PushHandler.open_pulls = []
        PushHandler.requests = []
        self.add_commit("impl/plain", "more.txt", b"more")
        self.push_and_sync("impl/plain")
        self.assertEqual([(r[0], r[2] and r[2]["body"]) for r in PushHandler.requests], [
            ("/repos/ozgb/btm/pulls?state=open&head=ozgb:impl%2Fplain", None), ("/repos/ozgb/btm/pulls", bk.PR_OPENED_BODY)])

    def test_a_push_with_no_commits_beyond_main_opens_none_until_the_branch_changes(self):
        self.commit_file("impl/ok", "ok/NONCONFORMANT.md", b"first")
        self.push_and_sync("impl/ok")
        PushHandler.open_pulls = []
        PushHandler.status = 422
        PushHandler.body = json.dumps({"errors": [{"message": "No commits between main and impl/ok"}]}).encode()
        PushHandler.requests = []
        self.add_commit("impl/ok", "ok/NONCONFORMANT.md", b"second")
        self.push_and_sync("impl/ok")
        self.assertEqual([r[0] for r in PushHandler.requests], [
            "/repos/ozgb/btm/pulls?state=open&head=ozgb:impl%2Fok", "/repos/ozgb/btm/pulls"])
        state = json.loads((self.session / bk.PUSH_STATE).read_text())
        self.assertNotIn("refs/heads/impl/ok", state["pr"])
        self.assertEqual(state["nocommits"]["refs/heads/impl/ok"], self.head("impl/ok"))
        self.push()
        self.push()
        self.assertEqual(len(PushHandler.requests), 2)
        self.assertEqual((self.session / "broker.log").read_text().count("none opened"), 1)
        PushHandler.status = 201
        PushHandler.body = b""
        self.add_commit("impl/ok", "ok/NONCONFORMANT.md", b"third")
        self.push_and_sync("impl/ok")
        self.assertEqual([r[0] for r in PushHandler.requests[2:]], ["/repos/ozgb/btm/pulls"])
        self.assertEqual(PushHandler.requests[-1][2]["body"], bk.pull_request_body("third", self.head("impl/ok")))
        self.assertIn("refs/heads/impl/ok", json.loads((self.session / bk.PUSH_STATE).read_text())["pr"])

    def test_an_open_pull_request_is_only_updated(self):
        self.commit_file("impl/ok", "ok/NONCONFORMANT.md", b"first")
        self.push_and_sync("impl/ok")
        PushHandler.requests = []
        self.add_commit("impl/ok", "ok/NONCONFORMANT.md", b"second")
        self.push_and_sync("impl/ok")
        self.assertEqual([r[0] for r in PushHandler.requests], [
            "/repos/ozgb/btm/pulls?state=open&head=ozgb:impl%2Fok", "/repos/ozgb/btm/pulls/7"])

    def test_an_unreachable_api_leaves_the_update_for_the_next_pass(self):
        self.commit_file("impl/ok", "NONCONFORMANT.md", b"first")
        self.push_and_sync("impl/ok")
        self.add_commit("impl/ok", "NONCONFORMANT.md", b"second")
        self.bundle("impl/ok")
        bk.sync_refs(self.session)
        bk.push_branches(self.session, self.token, str(self.remote), "ozgb/btm", "http://127.0.0.1:9", wasm_dirs=[self.wasm_dir])
        self.assertIn("pull request for impl/ok failed", (self.session / "broker.log").read_text())
        before = len(PushHandler.requests)
        self.push()
        self.assertEqual(PushHandler.requests[before][0], "/repos/ozgb/btm/pulls?state=open&head=ozgb:impl%2Fok")
        self.assertEqual(PushHandler.requests[-1][0], "/repos/ozgb/btm/pulls/7")

    def test_a_refused_file_keeps_the_fixed_body_and_is_logged_once(self):
        cases = {"binary": b"\xff\xfe not utf-8", "nul": b"a\0b", "big": b"x" * (bk.MAX_NONCONFORMANT + 1)}
        for name, content in cases.items():
            with self.subTest(name):
                PushHandler.requests = []
                self.commit_file(f"impl/{name}", "NONCONFORMANT.md", content)
                self.push_and_sync(f"impl/{name}")
                self.assertEqual(PushHandler.requests[0][2]["body"], bk.PR_OPENED_BODY)
                self.push()
                self.assertEqual(len(PushHandler.requests), 1)
                self.assertEqual((self.session / "broker.log").read_text().count(f"NONCONFORMANT.md of impl/{name} not used"), 1)

    def test_a_symlink_is_refused(self):
        self.commit_file("impl/link", "notes.txt", b"fine")
        env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
               "GIT_COMMITTER_EMAIL": "t@t", "GIT_CONFIG_GLOBAL": "/dev/null"}
        subprocess.run(["git", "-C", str(self.work), "checkout", "-q", "impl/link"], check=True)
        (self.work / "NONCONFORMANT.md").symlink_to("/etc/hostname")
        subprocess.run(["git", "-C", str(self.work), "add", "NONCONFORMANT.md"], check=True, env=env)
        subprocess.run(["git", "-C", str(self.work), "commit", "-qm", "link"], check=True, env=env)
        subprocess.run(["git", "-C", str(self.work), "checkout", "-q", "main"], check=True)
        self.push_and_sync("impl/link")
        self.assertEqual(PushHandler.requests[0][2]["body"], bk.PR_OPENED_BODY)
        self.assertIn("is not a regular file", (self.session / "broker.log").read_text())

    def test_the_body_is_cut_to_githubs_limit(self):
        text = "y" * (bk.PR_BODY_LIMIT + 5000)
        self.commit_file("impl/long", "NONCONFORMANT.md", text.encode())
        self.push_and_sync("impl/long")
        body = PushHandler.requests[0][2]["body"]
        self.assertEqual(len(body), bk.PR_BODY_LIMIT)
        self.assertTrue(body.endswith(bk.PR_BODY_CUT))
        self.assertIn("y" * 1000, body)
        short = bk.pull_request_body("z" * 100, "0" * 40)
        self.assertTrue(short.endswith("z" * 100))

    def test_token_is_in_no_log_config_or_environment(self):
        self.bundle("impl/ok")
        bk.sync_refs(self.session)
        before = dict(os.environ)
        self.push()
        self.assertEqual(dict(os.environ), before)
        self.assertNotIn(FAKE_TOKEN, "".join(os.environ.values()))
        leaks = [str(p) for p in self.session.rglob("*") if p.is_file() and FAKE_TOKEN.encode() in p.read_bytes()]
        self.assertEqual(leaks, [])
        self.assertTrue(self.remote_refs())

    def test_bad_token_files_push_nothing(self):
        self.bundle("impl/ok")
        bk.sync_refs(self.session)
        for name, token in (("absent", self.dir / "absent"), ("empty", make_secret(self.dir, "e", "")),
                            ("loose", make_secret(self.dir, "l", FAKE_TOKEN, 0o644))):
            self.push(token)
            self.assertEqual(self.remote_refs(), [], name)
        self.assertEqual(PushHandler.requests, [])
        self.assertIn("push skipped", (self.session / "broker.log").read_text())

    def test_failed_push_is_retried_without_a_pull_request(self):
        self.bundle("impl/ok")
        bk.sync_refs(self.session)
        bk.push_branches(self.session, self.token, str(self.dir / "no-such-remote.git"), "ozgb/btm", self.api)
        self.assertEqual(PushHandler.requests, [])
        self.assertIn("push refused", (self.session / "broker.log").read_text())
        self.push()
        self.assertEqual(len(PushHandler.requests), 1)

    def test_askpass_prints_the_variable_and_the_environment_stays_clean(self):
        out = subprocess.run([str(bk.ASKPASS), "Password for x: "], capture_output=True, text=True, env={bk.TOKEN_ENV: FAKE_TOKEN})
        self.assertEqual(out.stdout.strip(), FAKE_TOKEN)

    def test_a_bundle_that_fails_to_verify_is_logged_once(self):
        self.bundle("impl/ok")
        host = self.dir / "host"
        subprocess.run(["git", "init", "-q", "-b", "main", str(host)], check=True)
        env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
               "GIT_COMMITTER_EMAIL": "t@t", "GIT_CONFIG_GLOBAL": "/dev/null"}
        for n in ("a", "b"):
            (host / "f").write_text(n)
            subprocess.run(["git", "-C", str(host), "add", "f"], check=True, env=env)
            subprocess.run(["git", "-C", str(host), "commit", "-qm", n], check=True, env=env)
        subprocess.run(["git", "-C", str(host), "bundle", "create", "-q", str(self.session / "outbox" / bk.BUNDLE_NAME), "main~1..main"], check=True)
        bk.sync_refs(self.session)
        bk.sync_refs(self.session)
        self.assertEqual((self.session / "broker.log").read_text().count("does not verify"), 1)
        self.assertFalse((self.session / bk.STATE_NAME).exists())


class PresentationRequestTests(unittest.TestCase):
    DIFFERENCE = {"scenario": "ui-dialogs", "frame": 12, "tick": 40, "scope": "interface", "item": "line 7"}
    LATER = {"scenario": "view-speed", "frame": None, "tick": None, "scope": "interface", "item": "frame"}

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.session = bk.prepare(Path(self.tmp.name) / "s")
        self.script = Path(self.tmp.name) / "fake_presentation_gate.py"
        self.write_script({"format": 1, "verdict": "differs", "gate": "forged", "id": "forged", "scopes": {
            "battle": "equal", "interface": {**self.DIFFERENCE, "what": "stored STORED-VALUE, got x"}, "sound": "equal"},
            "differences": {"interface": [{**self.DIFFERENCE, "what": "stored STORED-VALUE, got x"},
                                          {**self.LATER, "what": "got MODULE-STRING", "log": "HOST-LOG"}]},
            "log": "STORED-LOG"})

    def write_script(self, result):
        self.script.write_text(
            "import json, sys\nfrom pathlib import Path\n"
            "out = Path(sys.argv[sys.argv.index('--out') + 1])\n"
            "Path(out.parent / 'argv.json').write_text(json.dumps(sys.argv))\n"
            "(out / 'logs').mkdir()\n(out / 'logs' / 'a.txt').write_text('SECRET-LOG')\n"
            f"(out / 'result.json').write_text(json.dumps({result!r}))\n"
            "print('STDOUT-ONLY')\n")

    def request(self, name, mode="tier\n", wasm=b"\0asm\1\0\0\0", extra=()):
        d = self.session / "outbox" / name
        d.mkdir()
        if mode is not None:
            (d / "presentation").write_text(mode)
        if wasm is not None:
            (d / "module.wasm").write_bytes(wasm)
        for file in extra:
            (d / file).write_bytes(ELF_HEADER if file == "core" else b"parser\n")
        (d / "ready").write_text("")

    def gate(self):
        return bk.make_presentation_gate(self.session, [sys.executable, str(self.script)])

    def answer(self, name, gate=None):
        bk.process_mailbox(self.session, bk.stub_gate, None, gate or self.gate())
        return json.loads((self.session / "inbox" / f"{name}.json").read_text())

    def test_a_ready_request_reaches_the_gate_and_only_the_cut_result_crosses(self):
        self.request("p1", "tier")
        answer = self.answer("p1")
        self.assertEqual(sorted(p.name for p in (self.session / "inbox").iterdir()), ["p1.json"])
        self.assertEqual(answer, {"gate": "presentationgate", "id": "p1", "verdict": "differs", "scopes": {
            "battle": "equal", "interface": self.DIFFERENCE, "sound": "equal"},
            "differences": {"interface": [self.DIFFERENCE, self.LATER]}})
        text = (self.session / "inbox" / "p1.json").read_text()
        for secret in ("STORED-VALUE", "STORED-LOG", "SECRET-LOG", "STDOUT-ONLY", "MODULE-STRING", "HOST-LOG", "forged"):
            self.assertNotIn(secret, text)
        work = self.session / "gate" / "p1"
        argv = json.loads((work / "argv.json").read_text())
        self.assertEqual(argv[1:], ["--check", "--module", str(work / "module.wasm"), "--out", str(work / "out"), "--tier"])

    def test_all_runs_every_recording_and_the_game_dir_is_forwarded(self):
        self.request("p2", "all\n")
        gate = bk.make_presentation_gate(self.session, [sys.executable, str(self.script)], game_dir="/g/ta")
        self.answer("p2", gate)
        argv = json.loads((self.session / "gate" / "p2" / "argv.json").read_text())
        self.assertNotIn("--tier", argv)
        self.assertEqual(argv[-2:], ["--game-dir", "/g/ta"])

    def test_an_empty_mode_is_the_tier(self):
        self.request("p3", "")
        self.answer("p3")
        self.assertIn("--tier", json.loads((self.session / "gate" / "p3" / "argv.json").read_text()))

    def test_an_equal_result_and_a_refused_module(self):
        self.write_script({"format": 1, "verdict": "equal", "scopes": {"battle": "equal", "display": "equal"}})
        self.request("e1")
        self.assertEqual(self.answer("e1"), {"gate": "presentationgate", "id": "e1", "verdict": "equal",
                                             "scopes": {"battle": "equal", "display": "equal"}})
        self.write_script({"format": 1, "verdict": "refused", "refusal": "import Send: the kind is not a PresentationCommandKind"})
        self.request("r1")
        self.assertEqual(self.answer("r1"), {"gate": "presentationgate", "id": "r1", "verdict": "refused",
                                             "refusal": "import Send: the kind is not a PresentationCommandKind"})

    def test_a_scenario_the_host_could_not_run_is_listed_and_the_others_judged(self):
        message = "testpresent: frame 2: presentation: frame 2: the input arrays take 194016 bytes and the scratch area holds 65536"
        source = ["testpresent: presentation_glue.cpp:1180: assertion s_feed.loadRecord failed",
                  "the run reached the time limit of 900 s in s_feed",
                  "testmode: PlayerView::DrawGame (game.cpp:42)", "testmode: cannot read C:/HOST-PATH/x",
                  message + " in s_feed", "the game exited with code 2 at game.cpp:42"]
        self.write_script({"format": 1, "verdict": "differs", "scopes": {"sound": "equal"}, "failed": [
            {"scenario": "console-burnall-big-map", "error": message},
            {"scenario": "ai-antinuke-pair", "error": "the game exited with code 2"},
            {"scenario": "long-greenhaven-8p", "error": "the run reached the time limit of 900 s"},
            *({"scenario": f"s{i}", "error": text} for i, text in enumerate(source))]})
        self.request("x1", "all\n")
        answer = self.answer("x1")
        self.assertEqual(answer, {"gate": "presentationgate", "id": "x1", "verdict": "differs", "scopes": {"sound": "equal"}, "failed": [
            {"scenario": "console-burnall-big-map", "error": message},
            {"scenario": "ai-antinuke-pair", "error": "the game exited with code 2"},
            {"scenario": "long-greenhaven-8p", "error": "the run reached the time limit of 900 s"},
            *({"scenario": f"s{i}", "error": bk.FAILED_TEXT} for i in range(len(source)))]})
        for secret in ("HOST-PATH", "presentation_glue", "s_feed", "PlayerView", "DrawGame", "game.cpp"):
            self.assertNotIn(secret, json.dumps(answer))
        for i, result in enumerate((
                {"verdict": "equal", "scopes": {"sound": "equal"}, "failed": [{"scenario": "a", "error": "x"}]},
                {"verdict": "differs", "scopes": {"sound": "equal"}, "failed": [{"scenario": "/HOST-PATH", "error": "x"}]},
                {"verdict": "differs", "scopes": {"sound": "equal"}, "failed": "a"})):
            self.write_script(result)
            self.request(f"x{i + 2}")
            answer = self.answer(f"x{i + 2}")
            self.assertEqual(answer["error"], "the gate stopped with an error", result)
            self.assertNotIn("HOST-PATH", json.dumps(answer))

    def test_every_differing_scenario_of_the_gates_own_result_crosses_and_no_string_of_the_run(self):
        names = ["ui-build-place", "ui-debug-keys", "view-acid-plants", "view-speed", "zz-trapped"]
        results = {
            "ui-build-place": {"battle": pg.Difference(35, 35, "ordered", "stored a, got MODULE-STRING"), "sound": None},
            "ui-debug-keys": {"battle": None, "sound": pg.Difference(None, None, "line 4", "sound line 4: got `MODULE-STRING`")},
            "view-acid-plants": {"battle": pg.Difference(None, None, "frame", "got MODULE-STRING"), "sound": None},
            "view-speed": {"battle": pg.Difference(7, 9, "count", "stored 1, got 2"), "sound": None},
            "zz-trapped": pg.RunError("HOST-LOG of the run"),
        }
        self.write_script(pg.result_json(names, results))
        self.request("d1", "all\n")
        answer = self.answer("d1")

        def line(scenario, frame, tick, scope, item):
            return {"scenario": scenario, "frame": frame, "tick": tick, "scope": scope, "item": item}

        battle = [line("ui-build-place", 35, 35, "battle", "ordered"), line("view-acid-plants", None, None, "battle", "frame"),
                  line("view-speed", 7, 9, "battle", "count")]
        sound = [line("ui-debug-keys", None, None, "sound", "line 4")]
        self.assertEqual(answer, {"gate": "presentationgate", "id": "d1", "verdict": "differs",
                                  "scopes": {"battle": battle[0], "sound": sound[0]},
                                  "differences": {"battle": battle, "sound": sound},
                                  "failed": [{"scenario": "zz-trapped", "error": bk.FAILED_TEXT}]})
        for secret in ("MODULE-STRING", "HOST-LOG", "stored"):
            self.assertNotIn(secret, json.dumps(answer))

    def test_a_refusal_carries_no_list_of_differences(self):
        self.write_script({"format": 1, "verdict": "refused", "refusal": "fuel: the module ran out of fuel",
                           "differences": {"battle": [{**self.DIFFERENCE, "scope": "battle"}]}, "failed": [
                               {"scenario": "ui-dialogs", "error": "the game exited with code 2"}]})
        self.request("rd")
        self.assertEqual(self.answer("rd"), {"gate": "presentationgate", "id": "rd", "verdict": "refused",
                                             "refusal": "fuel: the module ran out of fuel"})

    def test_a_list_of_differences_of_another_form_is_an_error(self):
        first, later = self.DIFFERENCE, self.LATER
        for i, differences in enumerate((
                None,
                [first, later],
                {},
                {"interface": []},
                {"interface": first},
                {"interface": [later]},
                {"interface": [later, first]},
                {"interface": [first, first]},
                {"interface": [first, {**later, "scope": "battle"}]},
                {"interface": [first, {**later, "item": "stored /home/HOST-PATH"}]},
                {"interface": [first, {**later, "item": "line 7\n"}]},
                {"interface": [first, {**later, "scenario": "/HOST-PATH"}]},
                {"interface": [first, {**later, "tick": "HOST-PATH"}]},
                {"interface": [first, "HOST-PATH"]},
                {"interface": [first], "battle": [{**first, "scope": "battle"}]},
                {"interface": [first], "HOST-PATH": [first]})):
            result = {"verdict": "differs", "scopes": {"battle": "equal", "interface": first}}
            if differences is not None:
                result["differences"] = differences
            self.write_script(result)
            self.request(f"dl{i}")
            answer = self.answer(f"dl{i}")
            self.assertEqual(answer.get("error"), "the gate stopped with an error", differences)
            self.assertNotIn("HOST-PATH", json.dumps(answer))
        self.write_script({"verdict": "equal", "scopes": {"battle": "equal"}, "differences": {"battle": [{**first, "scope": "battle"}]}})
        self.request("dle")
        self.assertEqual(self.answer("dle")["error"], "the gate stopped with an error")

    def test_a_verdict_over_every_recording_differing_in_every_scope_crosses_whole(self):
        names = sorted(p.stem for p in bk.SCENARIOS.glob("*.txt"))
        results = {name: {scope: pg.Difference(2**31 - 1, 2**31 - 1, "setup line 123456", "x") for scope in bk.PRESENTATION_SCOPES}
                   for name in names}
        self.write_script(pg.result_json(names, results))
        self.request("all", "all\n")
        answer = self.answer("all")
        self.assertEqual({scope: [d["scenario"] for d in found] for scope, found in answer["differences"].items()},
                         {scope: names for scope in bk.PRESENTATION_SCOPES})
        self.assertLess((self.session / "gate" / "all" / "out" / "result.json").stat().st_size, bk.MAX_RESULT // 4)

    def test_no_scenario_run_to_its_end_is_an_error_that_blames_no_one(self):
        self.write_script({"format": 1, "error": "no scenario ran to its end", "reason": "no-run"})
        self.request("n1", "all\n")
        answer = self.answer("n1")
        self.assertEqual((answer["reason"], answer["error"]), ("no-run", "no scenario ran to its end"))
        self.assertNotIn("verdict", answer)
        self.assertNotIn("host", answer["error"])

    def test_a_scenario_name_with_a_trailing_newline_is_refused(self):
        for i, result in enumerate((
                {"verdict": "differs", "scopes": {"battle": {**self.DIFFERENCE, "scenario": "a\n"}}},
                {"verdict": "differs", "scopes": {"sound": "equal"}, "failed": [{"scenario": "a\n", "error": "x"}]})):
            self.write_script(result)
            self.request(f"nl{i}")
            self.assertEqual(self.answer(f"nl{i}")["error"], "the gate stopped with an error", result)

    def test_a_listed_refusal_passes_and_one_with_a_name_of_the_modules_does_not(self):
        listed = "import Target: a name has a byte the display log spells with %: below 0x21 or above 0x7e"
        for i, (text, passed) in enumerate(((listed, listed),
                                            ("import Pixels: a picture name without its frame", "import Pixels: a picture name without its frame"),
                                            ("load: the module has an import the interface does not list",
                                             "load: the module has an import the interface does not list"),
                                            ("load: the module has an import SECRET", "the module was refused"),
                                            ("import Pixels: a picture name without its frame: SECRET", "the module was refused"),
                                            ("import Send: SECRET", "the module was refused"))):
            self.write_script({"format": 1, "verdict": "refused", "refusal": text})
            self.request(f"l{i}")
            self.assertEqual(self.answer(f"l{i}")["refusal"], passed, text)

    def test_a_refused_scenario_is_named_only_when_the_gate_has_it(self):
        for i, (name, kept) in enumerate((("display-tab-menu", True), ("no-such-scenario", False), ("../scenarios", False),
                                          ("display-tab-menu\n", False), (7, False))):
            self.write_script({"format": 1, "verdict": "refused", "scenario": name, "refusal": "fuel: the module ran out of fuel"})
            self.request(f"s{i}")
            self.assertEqual(self.answer(f"s{i}").get("scenario"), name if kept else None, name)

    def test_a_module_that_runs_out_of_fuel_is_refused(self):
        self.write_script({"format": 1, "verdict": "refused", "refusal": "fuel: the module ran out of fuel"})
        self.request("f1")
        self.assertEqual(self.answer("f1"), {"gate": "presentationgate", "id": "f1", "verdict": "refused",
                                             "refusal": "fuel: the module ran out of fuel"})

    def test_a_refusal_with_other_characters_is_a_fixed_text(self):
        for i, text in enumerate(("import Send: a \u00e9 b", "import Send: a `b`", "import Send: a\\nb", "fuel: /home/x\tpath", "nope: x")):
            self.write_script({"format": 1, "verdict": "refused", "refusal": text})
            self.request(f"c{i}")
            self.assertEqual(self.answer(f"c{i}")["refusal"], "the module was refused", text)

    def test_a_refusal_is_one_line_of_the_form_or_a_fixed_text(self):
        self.write_script({"format": 1, "verdict": "refused", "refusal": "import Send: a\nHOST-PATH /home/x"})
        self.request("r2")
        answer = self.answer("r2")
        self.assertEqual(answer["refusal"], "the module was refused")
        self.assertNotIn("HOST-PATH", json.dumps(answer))

    def test_a_result_of_another_form_is_an_error(self):
        bad = [
            {"verdict": "equal", "scopes": {"battle": {"scenario": "x", "frame": 1, "tick": 1, "scope": "battle", "item": "count"}}},
            {"verdict": "differs", "scopes": {"battle": "equal"}},
            {"verdict": "differs", "scopes": {"battle": {**self.DIFFERENCE, "item": "stored /home/HOST-PATH"}}},
            {"verdict": "differs", "scopes": {"battle": {**self.DIFFERENCE, "frame": "1"}}},
            {"verdict": "differs", "scopes": ["battle"]},
            {"verdict": "maybe", "scopes": {}},
            {"scopes": {}},
        ]
        for i, result in enumerate(bad):
            self.write_script(result)
            self.request(f"b{i}")
            answer = self.answer(f"b{i}")
            self.assertEqual(answer["error"], "the gate stopped with an error", result)
            self.assertNotIn("HOST-PATH", json.dumps(answer))

    def test_a_host_fault_a_timeout_and_no_result_are_errors(self):
        self.write_script({"error": "wine: /home/HOST-PATH", "reason": "host-runtime"})
        self.request("h1")
        answer = self.answer("h1")
        self.assertEqual((answer["gate"], answer["reason"], answer["error"]), ("presentationgate", "host-runtime", bk.HOST_REASONS["host-runtime"]))
        self.assertNotIn("HOST-PATH", json.dumps(answer))
        silent = Path(self.tmp.name) / "silent.py"
        silent.write_text("import sys\nsys.exit(3)\n")
        self.request("h2")
        self.assertEqual(self.answer("h2", bk.make_presentation_gate(self.session, [sys.executable, str(silent)]))["error"],
                         "the gate wrote no usable result (exit 3)")
        sleeper = Path(self.tmp.name) / "sleep.py"
        sleeper.write_text("import time\ntime.sleep(30)\n")
        self.request("h3")
        answer = self.answer("h3", bk.make_presentation_gate(self.session, [sys.executable, str(sleeper)], timeout=1))
        self.assertEqual(answer["reason"], "host-timeout")

    def test_malformed_requests_get_an_error_and_never_reach_the_gate(self):
        def gate(*args):
            self.fail("the presentation gate ran")

        self.request("nomodule", wasm=None)
        self.request("badwasm", wasm=b"nope")
        self.request("badmode", "everything")
        self.request("withcore", extra=("core",))
        self.request("withsub", extra=("subsystem",))
        self.request("link")
        mode = self.session / "outbox" / "link" / "presentation"
        mode.unlink()
        mode.symlink_to("/etc/hostname")
        for name in ("nomodule", "badwasm", "badmode", "withcore", "withsub", "link"):
            self.assertIn("error", self.answer(name, gate), name)

    def test_too_large_module_is_refused(self):
        self.request("big")
        with mock.patch.object(bk, "MAX_WASM", 4):
            self.assertIn("too large", self.answer("big")["error"])

    def test_a_review_broker_answers_with_an_error(self):
        self.request("rv")
        bk.process_mailbox(self.session, bk.no_gate, bk.no_gate, bk.no_gate)
        self.assertEqual(json.loads((self.session / "inbox" / "rv.json").read_text())["error"], bk.NO_GATE)

    def test_module_and_core_requests_still_work(self):
        d = self.session / "outbox" / "m1"
        d.mkdir()
        (d / "module.wasm").write_bytes(b"\0asm\1\0\0\0")
        (d / "subsystem").write_text("parser\n")
        (d / "ready").write_text("")
        self.assertEqual(self.answer("m1")["subsystem"], "parser")


def leb(value):
    out = bytearray()
    while True:
        byte = value & 0x7F
        value >>= 7
        out.append(byte | (0x80 if value else 0))
        if not value:
            return bytes(out)


def wasm_name(text):
    data = text.encode()
    return leb(len(data)) + data


def wasm_module(rustc, code=b""):
    payload = wasm_name("producers") + leb(1) + wasm_name("processed-by") + leb(1) + wasm_name("rustc") + wasm_name(rustc)
    module = hb.WASM_MAGIC + b"\0" + leb(len(payload)) + payload
    if code:
        module += b"\x0a" + leb(len(code)) + code
    return module


class HeadBuildTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        self.versions = hb.pinned_versions()
        self.rustc = f"{self.versions['rust']} (abc 2026-01-01)"
        self.bin = self.tmp / "bin"
        self.bin.mkdir()
        self.fake_tools(self.versions["rust"])
        self.repo = self.tmp / "repo"
        crate = self.repo / "crate"
        crate.mkdir(parents=True)
        (crate / "build.sh").write_text("touch built\ncp module.bin module.wasm\necho 'worst stack depth 9'\n")
        (crate / "module.bin").write_bytes(wasm_module(self.rustc, b"head"))
        self.env = {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1", "GIT_AUTHOR_NAME": "t",
                    "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}
        subprocess.run(["git", "init", "-q", str(self.repo)], check=True, env=self.env)
        subprocess.run(["git", "-C", str(self.repo), "add", "-A"], check=True, env=self.env)
        subprocess.run(["git", "-C", str(self.repo), "commit", "-qm", "head"], check=True, env=self.env)
        self.session = self.tmp / "session"

    def fake_tools(self, rust):
        lines = {"rustc": f"rustc {rust} (abc 2026-01-01)", "cargo": f"cargo {rust} (abc 2026-01-01)",
                 "wasm-ld": f"LLD {self.versions['wasm-ld']} (compatible with GNU linkers)",
                 "wasm-tools": f"wasm-tools {self.versions['wasm-tools']} (abc 2026-01-01)"}
        for tool, line in lines.items():
            path = self.bin / tool
            path.write_text(f"#!/bin/sh\necho '{line}'\n")
            path.chmod(0o755)

    def judged(self, request, module, verdict):
        (self.session / "gate" / request).mkdir(parents=True)
        (self.session / "gate" / request / "module.wasm").write_bytes(module)
        (self.session / "inbox").mkdir(exist_ok=True)
        (self.session / "inbox" / f"{request}.json").write_text(json.dumps({"gate": "presentationgate", "verdict": verdict}))

    def headbuild(self, *extra):
        out, err = io.StringIO(), io.StringIO()
        argv = ["--repo", str(self.repo), "--commit", "HEAD", "--crate", "crate", "--out", str(self.tmp / "out"), *extra]
        with mock.patch.dict(os.environ, {"PATH": f"{self.bin}:{os.environ['PATH']}"}), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = hb.main(argv)
        return code, out.getvalue(), err.getvalue()

    def test_pins_match_the_image_check(self):
        required = re.search(r'"rustc ([0-9.]+) "', (Path(hb.HERE) / "build-image.sh").read_text()).group(1)
        self.assertEqual(self.versions["rust"], required)

    def test_producers(self):
        self.assertEqual(hb.producers(wasm_module(self.rustc)), {"processed-by": [("rustc", self.rustc)]})
        self.assertEqual(hb.producers(hb.WASM_MAGIC), {})

    def test_same_module_names_the_last_matching_request(self):
        self.judged("req1", wasm_module(self.rustc, b"older"), "differs")
        self.judged("req2", wasm_module(self.rustc, b"head"), "differs")
        self.judged("req10", wasm_module(self.rustc, b"head"), "equal")
        code, out, _ = self.headbuild("--session", str(self.session))
        self.assertEqual(code, 0, out)
        self.assertIn("same as req2: differs", out)
        self.assertIn("build.sh: exit 0, last line 'worst stack depth 9'", out)
        self.assertTrue(out.rstrip().endswith("headbuild: same module, judged equal in req10"), out)

    def test_different_module_shows_the_sections(self):
        self.judged("req1", wasm_module("1.0.0 (old)", b"head"), "equal")
        code, out, _ = self.headbuild("--session", str(self.session))
        self.assertEqual(code, 1, out)
        self.assertIn("custom 'producers'", out)
        self.assertIn("1.0.0 (old)", out)

    def test_module_file(self):
        module = self.tmp / "module.wasm"
        module.write_bytes(wasm_module(self.rustc, b"head"))
        code, out, _ = self.headbuild("--module", str(module))
        self.assertEqual(code, 0, out)
        self.assertIn("headbuild: same module", out)

    def test_uncommitted_change_is_not_built(self):
        (self.repo / "crate" / "module.bin").write_bytes(wasm_module(self.rustc, b"edited"))
        self.judged("req1", wasm_module(self.rustc, b"head"), "equal")
        code, out, _ = self.headbuild("--session", str(self.session))
        self.assertEqual(code, 0, out)

    def test_other_rustc_is_refused_before_the_build(self):
        self.fake_tools("1.99.1")
        self.judged("req1", wasm_module(self.rustc, b"head"), "equal")
        code, _, err = self.headbuild("--session", str(self.session))
        self.assertEqual(code, 2)
        self.assertIn("rustc", err)
        self.assertFalse((self.tmp / "out" / "tree" / "crate" / "built").exists())

    def test_module_of_another_rustc_is_refused(self):
        (self.repo / "crate" / "module.bin").write_bytes(wasm_module("1.99.1 (Fedora)", b"head"))
        subprocess.run(["git", "-C", str(self.repo), "commit", "-qam", "other"], check=True, env=self.env)
        self.judged("req1", wasm_module("1.99.1 (Fedora)", b"head"), "equal")
        code, _, err = self.headbuild("--session", str(self.session))
        self.assertEqual(code, 2)
        self.assertIn("names rustc", err)

    def test_failed_build(self):
        (self.repo / "crate" / "build.sh").write_text("echo broken\nexit 4\n")
        subprocess.run(["git", "-C", str(self.repo), "commit", "-qam", "break"], check=True, env=self.env)
        self.judged("req1", wasm_module(self.rustc, b"head"), "equal")
        code, out, _ = self.headbuild("--session", str(self.session))
        self.assertEqual(code, 3)
        self.assertIn("build.sh: exit 4, last line 'broken'", out)

    def test_out_must_be_empty(self):
        (self.tmp / "out").mkdir()
        (self.tmp / "out" / "x").write_text("")
        code, _, err = self.headbuild("--module", str(self.tmp / "out" / "x"))
        self.assertEqual(code, 2)
        self.assertIn("not empty", err)



FAKE_BWRAP = """#!/usr/bin/env python3
import os, shutil, sys
argv = sys.argv[1:]
tree = argv[argv.index("/work") - 1]
command = argv[-1]
with open(os.environ["FAKE_BWRAP_LOG"], "a") as log:
    log.write(("net " if "--share-net" in argv else "offline ") + command + "\\n")
if "--share-net" in argv:
    sys.exit(0)
core = os.path.join(tree, "core")
if os.path.exists(os.path.join(core, "fail")):
    print("error: could not compile")
    sys.exit(5)
release = os.path.join(core, "target", "x86_64-unknown-linux-musl", "release")
os.makedirs(release, exist_ok=True)
shutil.copy(os.path.join(core, "core.bin"), os.path.join(release, "core"))
print("Finished release")
"""


class HeadBuildCoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        self.bin = self.tmp / "bin"
        self.bin.mkdir()
        (self.bin / "bwrap").write_text(FAKE_BWRAP)
        (self.bin / "bwrap").chmod(0o755)
        self.log = self.tmp / "bwrap.log"
        self.image = self.tmp / "cleanroom.smolmachine"
        self.image.write_bytes(b"image")
        self.sha = hashlib.sha256(b"image").hexdigest()
        self.cache = self.tmp / "cache"
        (self.cache / self.sha / "root").mkdir(parents=True)
        (self.cache / self.sha / "unpacked").write_text("x\n")
        self.datakit = self.tmp / "datakit"
        self.datakit.mkdir()
        self.repo = self.tmp / "repo"
        for crate in ("core", "files", "core/target/old"):
            (self.repo / crate).mkdir(parents=True)
            (self.repo / crate / "Cargo.toml").write_text("[package]\n")
        (self.repo / "core" / "build_modules.sh").write_text("true\n")
        (self.repo / "core" / "core.bin").write_bytes(b"\x7fELF head")
        (self.repo / ".gitignore").write_text("")
        self.env = {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1", "GIT_AUTHOR_NAME": "t",
                    "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}
        subprocess.run(["git", "init", "-q", str(self.repo)], check=True, env=self.env)
        subprocess.run(["git", "-C", str(self.repo), "add", "-Af"], check=True, env=self.env)
        subprocess.run(["git", "-C", str(self.repo), "commit", "-qm", "head"], check=True, env=self.env)
        self.session = self.tmp / "session"

    def judged(self, request, core, verdict, fast=False):
        (self.session / "gate" / request).mkdir(parents=True)
        (self.session / "gate" / request / "core").write_bytes(core)
        (self.session / "inbox").mkdir(exist_ok=True)
        result = {"gate": "coregate", "verdict": verdict, **({"fast": True} if fast else {})}
        (self.session / "inbox" / f"{request}.json").write_text(json.dumps(result))

    def headbuild(self, *extra, image=True):
        out, err = io.StringIO(), io.StringIO()
        argv = ["--repo", str(self.repo), "--commit", "HEAD", "--core", "--out", str(self.tmp / "out"),
                "--root-cache", str(self.cache), *extra]
        if image:
            argv += ["--image", str(self.image), "--datakit", str(self.datakit)]
        env = {"PATH": f"{self.bin}:{os.environ['PATH']}", "FAKE_BWRAP_LOG": str(self.log)}
        with mock.patch.dict(os.environ, env), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = hb.main(argv)
        return code, out.getvalue(), err.getvalue()

    def calls(self):
        return self.log.read_text().splitlines()

    def test_same_core_names_the_last_matching_request(self):
        self.judged("req1", b"\x7fELF head", "failed", fast=True)
        self.judged("req2", b"\x7fELF older", "failed")
        self.judged("req3", b"\x7fELF head", "failed")
        code, out, _ = self.headbuild("--session", str(self.session))
        self.assertEqual(code, 0, out)
        self.assertIn("same as req1: failed (fast)", out)
        self.assertNotIn("same as req2", out)
        self.assertTrue(out.rstrip().endswith("headbuild: same core, judged failed in req3"), out)
        fetch, build = self.calls()
        self.assertTrue(fetch.startswith("net "), fetch)
        self.assertIn("(cd /work/core && cargo fetch)", fetch)
        self.assertIn("(cd /work/files && cargo fetch)", fetch)
        self.assertNotIn("target", fetch)
        self.assertTrue(build.startswith("offline cd /work/core && "), build)
        self.assertTrue(build.endswith("sh build_modules.sh && cargo build --release --target x86_64-unknown-linux-musl"), build)

    def test_launch_record_gives_the_image_and_data_kit(self):
        self.judged("req1", b"\x7fELF head", "equal")
        record = {"image": str(self.image), "sha256": self.sha, "datakit": str(self.datakit)}
        (self.session / "launch.json").write_text(json.dumps(record))
        code, out, _ = self.headbuild("--session", str(self.session), image=False)
        self.assertEqual(code, 0, out)
        self.assertIn("headbuild: same core, judged equal in req1", out)

    def test_image_other_than_the_sessions_is_refused(self):
        self.judged("req1", b"\x7fELF head", "equal")
        record = {"image": str(self.image), "sha256": "0" * 64, "datakit": str(self.datakit)}
        (self.session / "launch.json").write_text(json.dumps(record))
        code, _, err = self.headbuild("--session", str(self.session))
        self.assertEqual(code, 2)
        self.assertIn("is not the image", err)
        self.assertFalse(self.log.exists())

    def test_no_image_is_refused(self):
        code, _, err = self.headbuild("--session", str(self.session), image=False)
        self.assertEqual(code, 2)
        self.assertIn("--image", err)

    def test_different_core(self):
        self.judged("req1", b"\x7fELF other", "equal")
        code, out, _ = self.headbuild("--session", str(self.session))
        self.assertEqual(code, 1, out)
        self.assertIn("headbuild: differs from every judged core; req1 is", out)

    def test_core_file_and_build_only(self):
        other = self.tmp / "core"
        other.write_bytes(b"\x7fELF head")
        code, out, _ = self.headbuild("--core-file", str(other))
        self.assertEqual(code, 0, out)
        self.assertTrue(out.rstrip().endswith("headbuild: same core"), out)
        shutil.rmtree(self.tmp / "out")
        code, out, _ = self.headbuild()
        self.assertEqual(code, 0, out)
        digest = hashlib.sha256(b"\x7fELF head").hexdigest()
        self.assertIn(f"head core: {digest} 9 bytes", out)

    def test_failed_build(self):
        (self.repo / "core" / "fail").write_text("")
        subprocess.run(["git", "-C", str(self.repo), "add", "-A"], check=True, env=self.env)
        subprocess.run(["git", "-C", str(self.repo), "commit", "-qm", "break"], check=True, env=self.env)
        code, out, _ = self.headbuild("--session", str(self.session))
        self.assertEqual(code, 3, out)
        self.assertIn("headbuild: build failed", out)
        self.assertIn("could not compile", (self.tmp / "out" / "build.log").read_text())

    def test_core_file_needs_core(self):
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            hb.main(["--repo", "r", "--commit", "c", "--crate", "x", "--out", "o", "--core-file", "f"])

    def test_container_shares_the_network_only_to_fetch(self):
        offline = hb.contained("/r", "/t", "/c", "/d", "cargo build", False)
        online = hb.contained("/r", "/t", "/c", "/d", "cargo fetch", True)
        for argv in (offline, online):
            self.assertEqual(argv[:4], ["bwrap", "--ro-bind", "/r", "/"])
            self.assertIn("--unshare-all", argv)
            self.assertIn("--clearenv", argv)
            pairs = list(zip(argv, argv[1:]))
            self.assertIn(("/t", "/work"), pairs)
            self.assertIn(("/c", "/home/agent/.cargo"), pairs)
            self.assertEqual(argv[argv.index("/data") - 2], "--ro-bind")
        self.assertNotIn("--share-net", offline)
        self.assertIn("CARGO_NET_OFFLINE", offline)
        self.assertIn("--share-net", online)

    def test_unpack_stops_after_the_layer(self):
        def tar_of(entries):
            buf = io.BytesIO()
            with tarfile.open(fileobj=buf, mode="w") as tar:
                for info, data in entries:
                    tar.addfile(info, io.BytesIO(data) if data is not None else None)
            return buf.getvalue()

        def info(name, kind=tarfile.REGTYPE, data=b"", link=""):
            entry = tarfile.TarInfo(name)
            entry.type, entry.size, entry.linkname, entry.mode = kind, len(data) if kind == tarfile.REGTYPE else 0, link, 0o755
            return entry, data if kind == tarfile.REGTYPE else None

        layer = tar_of([info("./usr", tarfile.DIRTYPE), info("./usr/bin", tarfile.DIRTYPE),
                        info("./usr/bin/cc", data=b"gcc"), info("./bin", tarfile.DIRTYPE),
                        info("./bin/sh", tarfile.SYMTYPE, link="/bin/busybox"), info("./dev", tarfile.DIRTYPE),
                        info("./dev/null", tarfile.CHRTYPE)])
        def member(entry, data):
            return entry.tobuf(tarfile.GNU_FORMAT) + (data or b"") + b"\0" * (-len(data or b"") % 512)

        disk = tarfile.TarInfo("storage.ext4")
        disk.size = 1 << 34
        packed = b"".join([member(*info("agent-rootfs.tar", data=b"agent")), member(*info("layers", tarfile.DIRTYPE)),
                           member(*info("layers/" + "a" * 64 + ".tar", data=layer)), disk.tobuf(tarfile.GNU_FORMAT),
                           b"SMOLPACK not tar" * 64])
        dest = self.tmp / "root"
        hb.unpack_layer(io.BytesIO(packed), dest)
        self.assertEqual((dest / "usr" / "bin" / "cc").read_bytes(), b"gcc")
        self.assertEqual(os.readlink(dest / "bin" / "sh"), "/bin/busybox")
        self.assertFalse((dest / "dev" / "null").exists())
        with self.assertRaises(hb.Refused):
            hb.unpack_layer(io.BytesIO(tar_of([info("agent-rootfs.tar", data=b"agent")])), self.tmp / "none")

    def add_submodule(self):
        sub = self.tmp / "sub"
        sub.mkdir()
        (sub / "lapi.c").write_text("lua\n")
        subprocess.run(["git", "init", "-q", str(sub)], check=True, env=self.env)
        subprocess.run(["git", "-C", str(sub), "add", "-A"], check=True, env=self.env)
        subprocess.run(["git", "-C", str(sub), "commit", "-qm", "sub"], check=True, env=self.env)
        subprocess.run(["git", "-C", str(self.repo), "-c", "protocol.file.allow=always", "submodule", "add", "-q", str(sub),
                        "lua/vendor/lua"], check=True, env=self.env, capture_output=True)
        subprocess.run(["git", "-C", str(self.repo), "commit", "-qm", "submodule"], check=True, env=self.env)
        return subprocess.run(["git", "-C", str(sub), "rev-parse", "HEAD"], check=True, capture_output=True,
                              text=True).stdout.strip()

    def test_submodule_comes_from_the_repos_own_objects(self):
        commit = self.add_submodule()
        code, out, _ = self.headbuild()
        self.assertEqual(code, 0, out)
        self.assertIn(f"submodule lua/vendor/lua at {commit[:12]} (from ", out)
        exported = self.tmp / "out" / "tree" / "lua" / "vendor" / "lua"
        self.assertEqual((exported / "lapi.c").read_text(), "lua\n")
        self.assertFalse((exported / ".git").exists())
        self.assertEqual(hb.gitlinks(self.repo, "HEAD"), [("lua/vendor/lua", commit)])

    def test_crates_inside_a_submodule_are_not_fetched(self):
        self.add_submodule()
        nested = self.tmp / "sub" / "tools" / "headers"
        nested.mkdir(parents=True)
        (nested / "Cargo.toml").write_text("[package]\n")
        subprocess.run(["git", "-C", str(self.tmp / "sub"), "add", "-A"], check=True, env=self.env)
        subprocess.run(["git", "-C", str(self.tmp / "sub"), "commit", "-qm", "crate"], check=True, env=self.env)
        vendored = self.repo / "lua" / "vendor" / "lua"
        subprocess.run(["git", "-C", str(vendored), "pull", "-q"], check=True, env=self.env, capture_output=True)
        subprocess.run(["git", "-C", str(self.repo), "commit", "-qam", "bump"], check=True, env=self.env)
        code, out, _ = self.headbuild()
        self.assertEqual(code, 0, out)
        self.assertTrue((self.tmp / "out" / "tree" / "lua" / "vendor" / "lua" / "tools" / "headers" / "Cargo.toml").is_file())
        fetch = self.calls()[0]
        self.assertIn("(cd /work/core && cargo fetch)", fetch)
        self.assertNotIn("/work/lua/vendor", fetch)
        self.assertEqual(hb.crate_dirs(self.tmp / "out" / "tree", ["lua/vendor"]), ["/work/core", "/work/files"])
        self.assertIn("/work/lua/vendor/lua/tools/headers", hb.crate_dirs(self.tmp / "out" / "tree"))

    def test_submodule_with_no_objects_and_no_https_url_is_refused(self):
        self.add_submodule()
        shutil.rmtree(self.repo / ".git" / "modules")
        shutil.rmtree(self.repo / "lua" / "vendor" / "lua")
        code, _, err = self.headbuild()
        self.assertEqual(code, 2)
        self.assertIn("no https url", err)
        self.assertFalse(self.log.exists())

    def test_launch_records_the_image(self):
        record = ln.record_launch(self.tmp, self.image, self.datakit)
        self.assertEqual(record, {"image": str(self.image), "sha256": self.sha, "datakit": str(self.datakit)})
        self.assertEqual(hb.launch_record(self.tmp), record)


if __name__ == "__main__":
    unittest.main()
