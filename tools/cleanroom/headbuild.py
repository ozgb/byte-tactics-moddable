"""Build a clean-room head's module on the host with the VM's toolchain, and check it is the module the gate judged.

    uv run tools/cleanroom/headbuild.py --repo TREE --commit SHA --crate DIR --out DIR (--session S | --module FILE)

Exports the committed tree of SHA from the git repository TREE (`git archive`, so nothing uncommitted takes part) into
OUT/tree, and runs `sh build.sh` in its crate directory DIR (such as `presentation`) with `RUSTUP_TOOLCHAIN` set to the
Rust version `Smolfile` installs in the VM image. Before it builds, it checks that `rustc` and `cargo` report that
version and `wasm-ld` and `wasm-tools` the versions `Smolfile` installs, as the build will find them on `PATH`, and that
the built module's producers section names that rustc. It prints build.sh's exit status and last line, and the sha256 and
size of the head's module.

With `--module FILE` it compares the head's module with FILE. With `--session S` it compares it with every gate request's
module the broker kept (`S/gate/ID/module.wasm`, the bytes the gate judged), and prints each request whose module is the
same with its verdict from `S/inbox/ID.json`, the last one again on the final line (`headbuild: same module, judged
VERDICT in ID`): that is the verdict the head carries.

Exit status: 0 when the head's module equals FILE, or the module of a request of S; 1 when it differs from each (it then
prints the sizes of the sections that differ from the last one and both producers sections); 2 when it refuses (a
toolchain at another version, an OUT that is not empty, a commit that does not resolve); 3 when build.sh fails.
"""

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
SMOLFILE = HERE / "Smolfile"
PINS = {
    "rust": r"rust-(\d+\.\d+\.\d+)-x86_64-unknown-linux-musl\.tar\.gz",
    "wasm-ld": r"for p in lld22 [^;]*; do [^\"]*\$p-(\d+\.\d+\.\d+)-r\d+\.apk",
    "wasm-tools": r"wasm-tools-(\d+\.\d+\.\d+)-x86_64-musl\.tar\.gz",
}
WASM_MAGIC = b"\0asm\1\0\0\0"
SECTION_NAMES = {
    0: "custom", 1: "type", 2: "import", 3: "function", 4: "table", 5: "memory", 6: "global", 7: "export", 8: "start",
    9: "element", 10: "code", 11: "data", 12: "datacount",
}


class Refused(Exception):
    """A reason the check cannot run."""


def pinned_versions(smolfile=SMOLFILE):
    """Return the versions of Rust, wasm-ld and wasm-tools that the VM image installs, read from its Smolfile."""
    text = Path(smolfile).read_text()
    versions = {}
    for tool, pattern in PINS.items():
        found = sorted(set(re.findall(pattern, text)))
        if len(found) != 1:
            raise Refused(f"{smolfile} names {len(found)} versions of {tool}, not one")
        versions[tool] = found[0]
    return versions


def tool_checks(versions):
    """Return (argv, the output's expected start) for each tool the build runs."""
    return [
        (["rustc", "--version"], f"rustc {versions['rust']} "),
        (["cargo", "--version"], f"cargo {versions['rust']} "),
        (["wasm-ld", "--version"], f"LLD {versions['wasm-ld']} "),
        (["wasm-tools", "--version"], f"wasm-tools {versions['wasm-tools']} "),
    ]


def check_toolchain(versions, env, cwd):
    """Raise Refused unless each tool, as the build finds it with env in cwd, reports its pinned version."""
    for argv, expected in tool_checks(versions):
        where = shutil.which(argv[0], path=env.get("PATH"))
        if where is None:
            raise Refused(f"{argv[0]} is not on PATH")
        run = subprocess.run(argv, env=env, cwd=cwd, capture_output=True, text=True)
        line = (run.stdout or run.stderr).strip().splitlines()[:1]
        line = line[0] if line else ""
        if run.returncode != 0 or not (line + " ").startswith(expected):
            raise Refused(f"{argv[0]} ({where}) reports {line!r}, not {expected.strip()!r}, the version the VM image builds "
                          f"with: put the rustup proxies first on PATH (PATH=$HOME/.cargo/bin:$PATH) and install that version")


def read_leb(data, pos):
    """Return (an unsigned LEB128 value at pos, the position after it)."""
    value = shift = 0
    while True:
        if pos >= len(data):
            raise ValueError("truncated LEB128")
        byte = data[pos]
        pos += 1
        value |= (byte & 0x7F) << shift
        shift += 7
        if not byte & 0x80:
            return value, pos


def read_name(data, pos):
    """Return (a length-prefixed UTF-8 string at pos, the position after it)."""
    length, pos = read_leb(data, pos)
    return data[pos:pos + length].decode("utf-8", "replace"), pos + length


def sections(data):
    """Return [(label, payload)] for each section of a wasm module, a custom section labelled by its name."""
    if not data.startswith(WASM_MAGIC):
        raise ValueError("not a wasm module")
    found = []
    pos = len(WASM_MAGIC)
    while pos < len(data):
        sid = data[pos]
        size, pos = read_leb(data, pos + 1)
        payload = data[pos:pos + size]
        pos += size
        if sid == 0:
            name, start = read_name(payload, 0)
            found.append((f"custom {name!r}", payload[start:]))
        else:
            found.append((SECTION_NAMES.get(sid, f"section {sid}"), payload))
    return found


def producers(data):
    """Return {field: [(name, version)]} from the module's producers section, empty when it has none."""
    for label, payload in sections(data):
        if label == "custom 'producers'":
            fields = {}
            count, pos = read_leb(payload, 0)
            for _ in range(count):
                field, pos = read_name(payload, pos)
                values, pos = read_leb(payload, pos)
                entries = []
                for _ in range(values):
                    name, pos = read_name(payload, pos)
                    version, pos = read_name(payload, pos)
                    entries.append((name, version))
                fields[field] = entries
            return fields
    return {}


def section_differences(a, b):
    """Return a line for each section label whose size or bytes differ between modules a and b."""
    sa, sb = sections(a), sections(b)
    lines = []
    for label in dict.fromkeys([label for label, _ in sa] + [label for label, _ in sb]):
        pa = [p for name, p in sa if name == label]
        pb = [p for name, p in sb if name == label]
        if pa != pb:
            lines.append(f"  {label}: {'+'.join(str(len(p)) for p in pa) or 'none'} bytes "
                         f"against {'+'.join(str(len(p)) for p in pb) or 'none'}")
    return lines


def describe(data):
    """Return `sha256 size` of a module."""
    return f"{hashlib.sha256(data).hexdigest()} {len(data)} bytes"


def export_tree(repo, commit, dest):
    """Write the committed tree of commit in repo to dest and return the commit's full sha."""
    resolved = subprocess.run(["git", "-C", str(repo), "rev-parse", "--verify", "--quiet", f"{commit}^{{commit}}"],
                              capture_output=True, text=True)
    if resolved.returncode != 0:
        raise Refused(f"{commit} is not a commit of {repo}")
    sha = resolved.stdout.strip()
    dest.mkdir(parents=True)
    archive = subprocess.Popen(["git", "-C", str(repo), "archive", "--format=tar", sha], stdout=subprocess.PIPE)
    with tarfile.open(fileobj=archive.stdout, mode="r|") as tar:
        tar.extractall(dest, filter="data")
    if archive.wait() != 0:
        raise Refused(f"git archive of {sha} failed")
    return sha


def session_requests(session):
    """Return [(request id, module bytes, result or None)] for each gate request of a session the broker kept."""
    found = []
    modules = Path(session).glob("gate/*/module.wasm")
    for module in sorted(modules, key=lambda path: [int(p) if p.isdigit() else p for p in re.split(r"(\d+)", path.parent.name)]):
        request = module.parent.name
        result_path = Path(session) / "inbox" / f"{request}.json"
        try:
            result = json.loads(result_path.read_text())
        except (OSError, ValueError):
            result = None
        found.append((request, module.read_bytes(), result))
    return found


def verdict_text(result):
    """Return a request result's verdict as a report line says it."""
    if result is None:
        return "no result"
    verdict = result.get("verdict") or f"error: {result.get('error', 'no verdict')}"
    return f"{verdict} (fast)" if result.get("fast") else verdict


def run(args, out=None):
    out = out or sys.stdout
    versions = pinned_versions(args.smolfile)
    work = Path(args.out).resolve()
    if work.exists() and any(work.iterdir()):
        raise Refused(f"{work} is not empty")
    tree = work / "tree"
    sha = export_tree(args.repo, args.commit, tree)
    crate = tree / args.crate
    if not (crate / "build.sh").is_file():
        raise Refused(f"{args.crate}/build.sh is not in {sha}")
    env = {**os.environ, "RUSTUP_TOOLCHAIN": versions["rust"]}
    check_toolchain(versions, env, crate)
    print(f"head {sha}: rustc {versions['rust']}, wasm-ld {versions['wasm-ld']}, wasm-tools {versions['wasm-tools']}",
          file=out)
    build = subprocess.run(["sh", "build.sh"], cwd=crate, env=env, capture_output=True, text=True)
    (work / "build.log").write_text(build.stdout + build.stderr)
    last = (build.stdout.strip().splitlines() or [""])[-1]
    print(f"build.sh: exit {build.returncode}, last line {last!r} (log in {work / 'build.log'})", file=out)
    if build.returncode != 0:
        print("headbuild: build.sh failed", file=out)
        return 3
    module = (crate / "module.wasm").read_bytes()
    rustc = [version for name, version in producers(module).get("processed-by", []) if name == "rustc"]
    if not rustc or not all(version.startswith(f"{versions['rust']} ") for version in rustc):
        raise Refused(f"the head's module names rustc {rustc or 'none'}, not {versions['rust']}")
    print(f"head module: {describe(module)}", file=out)
    if args.module:
        judged = [(Path(args.module).name, Path(args.module).read_bytes(), None)]
    else:
        judged = session_requests(args.session)
        if not judged:
            raise Refused(f"{args.session} kept no gate request's module")
    matches = [(request, result) for request, data, result in judged if data == module]
    for request, result in matches:
        print(f"same as {request}" + ("" if args.module else f": {verdict_text(result)}"), file=out)
    if matches:
        print("headbuild: same module" + ("" if args.module else f", judged {verdict_text(matches[-1][1])} in {matches[-1][0]}"),
              file=out)
        return 0
    request, data, _ = judged[-1]
    print(f"headbuild: differs from every judged module; {request} is {describe(data)}:", file=out)
    for line in section_differences(data, module):
        print(line, file=out)
    print(f"  producers of {request}: {producers(data)}", file=out)
    print(f"  producers of the head: {producers(module)}", file=out)
    return 1


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--repo", required=True, help="the git repository that holds the head (the session's tree or a btm clone)")
    ap.add_argument("--commit", required=True, help="the head to build")
    ap.add_argument("--crate", required=True, help="the crate directory in the tree, which holds build.sh")
    ap.add_argument("--out", required=True, help="an empty or new directory for the exported tree and the build log")
    judged = ap.add_mutually_exclusive_group(required=True)
    judged.add_argument("--session", help="a session directory: compare with each gate request's module")
    judged.add_argument("--module", help="compare with this module")
    ap.add_argument("--smolfile", default=str(SMOLFILE), help=argparse.SUPPRESS)
    args = ap.parse_args(argv)
    try:
        return run(args)
    except Refused as err:
        print(f"headbuild: refused: {err}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
