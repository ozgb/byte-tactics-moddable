"""Build a clean-room head's module or core on the host as the VM builds it, and check it is the one the gate judged.

    uv run tools/cleanroom/headbuild.py --repo TREE --commit SHA --crate DIR --out DIR [--session S | --module FILE]
    uv run tools/cleanroom/headbuild.py --repo TREE --commit SHA --core --out DIR [--image FILE --datakit DIR] [--session S | --core-file FILE]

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

With `--core` it builds the engine core instead, in the session image's own userland: it unpacks the root layer of the
`.smolmachine` IMAGE (once, into a cache keyed by the image's sha256), and runs the build in a bubblewrap container whose
root is that layer, read-only, with the tree at /work, a fresh cargo home at /home/agent/.cargo and the data kit read-only
at /data, the paths of a session. Each git submodule the head pins (btm's `lua/vendor`) goes into the tree at its pinned
commit first, taken from TREE's own submodule objects when they hold it and else fetched over https from the url in the
head's `.gitmodules` (that commit only, on the host). The container fetches the crates with network (`cargo fetch` in each crate outside the
submodules, which runs none of the tree's code), then builds with none: `sh build_modules.sh` (when the crate has one) and `cargo build --release
--target x86_64-unknown-linux-musl` in the crate directory (`core` by default), as btm's gate builds it. The core is
`target/x86_64-unknown-linux-musl/release/core`. With `--session S` it compares it with every
core request's `S/gate/ID/core` and ends `headbuild: same core, judged VERDICT in ID`; with `--core-file FILE` with FILE.
IMAGE and DATAKIT default to the ones `launch.py` recorded in `S/launch.json`.

Without `--session`, `--module` or `--core-file` it only builds and prints the sha256.

Exit status: 0 when the head's module (or core) equals FILE, or the one of a request of S, or when nothing is compared; 1
when it differs from each (it then prints the sizes of the sections that differ from the last one and both producers
sections, for a module); 2 when it refuses (a toolchain at another version, an OUT that is not empty, a commit that does
not resolve, an image other than the session's, a submodule it cannot get); 3 when the build fails.
"""

import argparse
import hashlib
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
SMOLFILE = HERE / "Smolfile"
ROOT_CACHE = Path.home() / ".cache" / "bt-headbuild"
GUEST_TREE = "/work"
GUEST_CARGO = "/home/agent/.cargo"
GUEST_DATA = "/data"
CORE_TARGET = "x86_64-unknown-linux-musl"
LAYER = re.compile(r"layers/[0-9a-f]{64}\.tar")
CRATE_SKIP = ("target", ".git")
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


def git_quiet_env():
    """Return an environment for host git runs that reads no system or global config and never prompts."""
    return {**os.environ, "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull, "GIT_TERMINAL_PROMPT": "0",
            "GIT_ALLOW_PROTOCOL": "https"}


def gitlinks(repo, sha):
    """Return [(path, commit)] for each submodule the tree of sha pins."""
    listing = subprocess.run(["git", "-C", str(repo), "ls-tree", "-r", "-z", sha], capture_output=True, check=True).stdout
    found = []
    for entry in listing.split(b"\0"):
        if entry.startswith(b"160000 commit "):
            meta, path = entry.split(b"\t", 1)
            found.append((path.decode(), meta.split()[2].decode()))
    return found


def submodule_entries(tree):
    """Return {path: (name, url)} from the exported tree's .gitmodules."""
    gitmodules = Path(tree) / ".gitmodules"
    if not gitmodules.is_file():
        return {}
    run = subprocess.run(["git", "config", "--file", str(gitmodules), "--get-regexp", r"^submodule\..*\.(path|url)$"],
                         capture_output=True, text=True, env=git_quiet_env())
    keys = {}
    for line in run.stdout.splitlines():
        key, _, value = line.partition(" ")
        name, _, field = key.removeprefix("submodule.").rpartition(".")
        keys.setdefault(name, {})[field] = value
    return {entry["path"]: (name, entry.get("url")) for name, entry in keys.items() if "path" in entry}


def has_commit(git_dir, commit):
    """Return whether the git directory git_dir holds commit."""
    return subprocess.run(["git", "--git-dir", str(git_dir), "cat-file", "-e", f"{commit}^{{commit}}"],
                          capture_output=True, env=git_quiet_env()).returncode == 0


def local_submodule_source(repo, path, name, commit):
    """Return a git directory of repo's own that holds a submodule's commit, or None."""
    common = subprocess.run(["git", "-C", str(repo), "rev-parse", "--path-format=absolute", "--git-common-dir"],
                            capture_output=True, text=True)
    candidates = [Path(repo) / path / ".git"]
    if common.returncode == 0:
        modules = Path(common.stdout.strip()) / "modules"
        candidates += [modules / name, modules / path]
    for candidate in candidates:
        if candidate.is_file() and candidate.read_text().startswith("gitdir: "):
            candidate = (candidate.parent / candidate.read_text().removeprefix("gitdir: ").strip()).resolve()
        if candidate.is_dir() and has_commit(candidate, commit):
            return candidate
    return None


def export_submodules(repo, sha, tree, work, out):
    """Write each submodule the head pins into the exported tree at its pinned commit, from repo's own objects or fetched.

    A submodule is fetched over https from its .gitmodules url, at the pinned commit only, into WORK/modules: git archive
    leaves submodules out, and the offline build has no network. Submodules of a submodule are left out, as btm's own
    checkouts leave them. Returns the paths written.
    """
    links = gitlinks(repo, sha)
    entries = submodule_entries(tree) if links else {}
    for index, (path, commit) in enumerate(links):
        if any(part in ("", ".", "..", ".git") for part in path.split("/")):
            raise Refused(f"submodule path {path!r} of {sha} is not a plain relative path")
        name, url = entries.get(path, (path, None))
        source = local_submodule_source(repo, path, name, commit)
        if source is not None:
            origin = f"from {source}"
        else:
            if not url or not url.startswith("https://"):
                raise Refused(f"submodule {path} at {commit[:12]} is not in {repo} and .gitmodules gives no https url for it: "
                              f"run git submodule update --init in {repo}")
            source = work / "modules" / f"{index}.git"
            subprocess.run(["git", "init", "-q", "--bare", str(source)], check=True, capture_output=True, env=git_quiet_env())
            fetch = subprocess.run(["git", "--git-dir", str(source), "fetch", "-q", "--depth", "1", "--no-tags", url, commit],
                                   capture_output=True, text=True, env=git_quiet_env())
            if fetch.returncode != 0 or not has_commit(source, commit):
                raise Refused(f"fetching submodule {path} at {commit[:12]} from {url} failed: "
                              f"{(fetch.stderr.strip().splitlines() or ['no commit'])[-1]}")
            origin = f"fetched from {url}"
        dest = Path(tree) / path
        dest.mkdir(parents=True, exist_ok=True)
        archive = subprocess.Popen(["git", "--git-dir", str(source), "archive", "--format=tar", commit], stdout=subprocess.PIPE,
                                   env=git_quiet_env())
        with tarfile.open(fileobj=archive.stdout, mode="r|") as tar:
            tar.extractall(dest, filter="data")
        if archive.wait() != 0:
            raise Refused(f"git archive of submodule {path} at {commit[:12]} failed")
        print(f"submodule {path} at {commit[:12]} ({origin})", file=out)
    return [path for path, _ in links]


def session_requests(session, name="module.wasm"):
    """Return [(request id, the file's bytes, result or None)] for each gate request of a session the broker kept that has it."""
    found = []
    modules = Path(session).glob(f"gate/*/{name}")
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


def file_sha256(path):
    """Return the sha256 of a file, read in pieces."""
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        for piece in iter(lambda: f.read(1 << 20), b""):
            digest.update(piece)
    return digest.hexdigest()


def open_zstd(path):
    """Open a zstd-compressed file for reading, or raise Refused when this Python can't."""
    try:
        from compression import zstd
    except ImportError as err:
        raise Refused("unpacking the image needs Python 3.14's compression.zstd: run headbuild.py through uv run") from err
    return zstd.open(path, "rb")


def root_member(member, dest):
    """Return a layer member as the tar filter passes it, or None for a device node or fifo, which the build needs none of."""
    if not (member.isreg() or member.isdir() or member.issym() or member.islnk()):
        return None
    return tarfile.tar_filter(member, dest)


def unpack_layer(packed, dest):
    """Unpack the root layer of an opened `.smolmachine` tar stream into dest.

    The stream is read no further than the layer: the storage disk after it is not in the compressed data.
    """
    with tarfile.open(fileobj=packed, mode="r|") as outer:
        for member in outer:
            if LAYER.fullmatch(member.name.removeprefix("./")):
                with tarfile.open(fileobj=outer.extractfile(member), mode="r|") as layer:
                    layer.extractall(dest, filter=root_member)
                return
    raise Refused("the image has no layer")


def image_root(image, cache=ROOT_CACHE, sha=None):
    """Return the unpacked root layer of a `.smolmachine` image, unpacking it into cache/SHA/root on first use."""
    sha = sha or file_sha256(image)
    home = Path(cache) / sha
    root = home / "root"
    if (home / "unpacked").is_file():
        return root
    home.mkdir(parents=True, exist_ok=True)
    partial = Path(tempfile.mkdtemp(prefix="root-", dir=home))
    try:
        with open_zstd(image) as packed:
            unpack_layer(packed, partial)
    except BaseException:
        shutil.rmtree(partial, ignore_errors=True)
        raise
    for mount in (GUEST_TREE, GUEST_DATA, "/home"):
        (partial / mount.lstrip("/")).mkdir(parents=True, exist_ok=True)
    if root.exists():
        shutil.rmtree(root)
    partial.rename(root)
    (home / "unpacked").write_text(f"{image}\n")
    return root


def contained(root, tree, cargo, datakit, command, network):
    """Return the bwrap argv that runs a shell command in the image root with the session's paths, with or without network."""
    argv = ["bwrap", "--ro-bind", str(root), "/", "--dev", "/dev", "--proc", "/proc", "--tmpfs", "/tmp", "--tmpfs", "/home",
            "--bind", str(tree), GUEST_TREE, "--bind", str(cargo), GUEST_CARGO, "--ro-bind", str(datakit), GUEST_DATA,
            "--unshare-all", "--die-with-parent", "--new-session", "--clearenv",
            "--setenv", "HOME", "/home/agent", "--setenv", "CARGO_HOME", GUEST_CARGO,
            "--setenv", "PATH", "/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"]
    if network:
        argv += ["--share-net", "--ro-bind", "/etc/resolv.conf", "/etc/resolv.conf"]
    else:
        argv += ["--setenv", "CARGO_NET_OFFLINE", "true"]
    return argv + ["--chdir", GUEST_TREE, "sh", "-c", command]


def crate_dirs(tree, submodules=()):
    """Return the guest path of every directory of the tree that holds a Cargo.toml, outside target, .git and the submodules."""
    found = []
    vendored = [Path(path).parts for path in submodules]
    for manifest in sorted(Path(tree).rglob("Cargo.toml")):
        rel = manifest.parent.relative_to(tree)
        inside = any(rel.parts[:len(parts)] == parts for parts in vendored)
        if not inside and not any(part in CRATE_SKIP for part in rel.parts):
            found.append(GUEST_TREE if rel == Path(".") else f"{GUEST_TREE}/{rel.as_posix()}")
    return found


def core_commands(tree, crate, submodules=()):
    """Return (the fetch command, the build command) of a core head, as the container runs them.

    A crate whose fetch fails does not stop the others: the offline build then names what it lacks. The core is built for
    CORE_TARGET even on the image's musl host, as btm's gate builds it: without --target the target's rustflags of its
    .cargo/config.toml reach the procedural macros too.
    """
    fetch = "; ".join(f"(cd {shlex.quote(d)} && cargo fetch) || echo {shlex.quote(f'headbuild: cargo fetch failed in {d}')}"
                      for d in crate_dirs(tree, submodules))
    fetch = fetch or "true"
    guest = shlex.quote(f"{GUEST_TREE}/{crate}")
    modules = "sh build_modules.sh && " if (Path(tree) / crate / "build_modules.sh").is_file() else ""
    return fetch, f"cd {guest} && rustc --version && {modules}cargo build --release --target {CORE_TARGET}"


def launch_record(session):
    """Return what launch.py recorded of a session's image and data kit, or {}."""
    try:
        record = json.loads((Path(session) / "launch.json").read_text())
    except (OSError, ValueError):
        return {}
    return record if isinstance(record, dict) else {}


def session_cores(session):
    """Return [(request id, core bytes, result or None)] for each core request of a session the broker kept."""
    return session_requests(session, "core")


def run_core(args, out):
    record = launch_record(args.session) if args.session else {}
    image = args.image or record.get("image")
    datakit = args.datakit or record.get("datakit")
    if not image or not Path(image).is_file():
        raise Refused(f"no image at {image!r}: give --image FILE.smolmachine, the image the session ran in")
    if not datakit or not Path(datakit).is_dir():
        raise Refused(f"no data kit at {datakit!r}: give --datakit DIR, the data kit the session had at /data")
    if shutil.which("bwrap") is None:
        raise Refused("bwrap is not on PATH")
    sha = file_sha256(image)
    if record.get("sha256") and record["sha256"] != sha:
        raise Refused(f"{image} is not the image {args.session} ran in (sha256 {record['sha256'][:16]}, not {sha[:16]})")
    work = Path(args.out).resolve()
    if work.exists() and any(work.iterdir()):
        raise Refused(f"{work} is not empty")
    tree = work / "tree"
    head = export_tree(args.repo, args.commit, tree)
    crate = args.crate or "core"
    if not (tree / crate / "Cargo.toml").is_file():
        raise Refused(f"{crate}/Cargo.toml is not in {head}")
    submodules = export_submodules(args.repo, head, tree, work, out)
    root = image_root(image, args.root_cache, sha)
    cargo = work / "cargo"
    cargo.mkdir()
    fetch, build = core_commands(tree, crate, submodules)
    print(f"head {head}: core in the userland of image {sha[:16]}", file=out)
    log = work / "build.log"
    with open(log, "w") as f:
        subprocess.run(contained(root, tree, cargo, Path(datakit).resolve(), fetch, True), stdout=f, stderr=subprocess.STDOUT)
        f.flush()
        built = subprocess.run(contained(root, tree, cargo, Path(datakit).resolve(), build, False), stdout=f,
                               stderr=subprocess.STDOUT)
    print(f"build: exit {built.returncode} (log in {log})", file=out)
    executable = tree / crate / "target" / CORE_TARGET / "release" / crate
    if built.returncode != 0 or not executable.is_file():
        print("headbuild: build failed", file=out)
        return 3
    core = executable.read_bytes()
    print(f"head core: {describe(core)} ({executable})", file=out)
    if args.core_file:
        judged = [(Path(args.core_file).name, Path(args.core_file).read_bytes(), None)]
    elif args.session:
        judged = session_cores(args.session)
        if not judged:
            raise Refused(f"{args.session} kept no core request's core")
    else:
        return 0
    return compare(judged, core, "core", bool(args.session), out)


def compare(judged, built, kind, with_verdicts, out):
    """Print the requests whose file is the built one and return 0, or print the last request's difference and return 1."""
    matches = [(request, result) for request, data, result in judged if data == built]
    for request, result in matches:
        print(f"same as {request}" + (f": {verdict_text(result)}" if with_verdicts else ""), file=out)
    if matches:
        print(f"headbuild: same {kind}" + (f", judged {verdict_text(matches[-1][1])} in {matches[-1][0]}" if with_verdicts else ""),
              file=out)
        return 0
    request, data, _ = judged[-1]
    print(f"headbuild: differs from every judged {kind}; {request} is {describe(data)}" + (":" if kind == "module" else ""),
          file=out)
    if kind == "module":
        for line in section_differences(data, built):
            print(line, file=out)
        print(f"  producers of {request}: {producers(data)}", file=out)
        print(f"  producers of the head: {producers(built)}", file=out)
    return 1


def run(args, out=None):
    out = out or sys.stdout
    if args.core:
        return run_core(args, out)
    if not args.crate:
        raise Refused("--crate is needed for a module")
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
    elif args.session:
        judged = session_requests(args.session)
        if not judged:
            raise Refused(f"{args.session} kept no gate request's module")
    else:
        return 0
    return compare(judged, module, "module", not args.module, out)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--repo", required=True, help="the git repository that holds the head (the session's tree or a btm clone)")
    ap.add_argument("--commit", required=True, help="the head to build")
    ap.add_argument("--crate", help="the crate directory in the tree, which holds build.sh (with --core: core)")
    ap.add_argument("--out", required=True, help="an empty or new directory for the exported tree and the build log")
    ap.add_argument("--core", action="store_true", help="build the engine core in the session image's userland")
    ap.add_argument("--image", help="with --core: the .smolmachine the session ran in (default: from S/launch.json)")
    ap.add_argument("--datakit", help="with --core: the data kit the session had at /data (default: from S/launch.json)")
    judged = ap.add_mutually_exclusive_group()
    judged.add_argument("--session", help="a session directory: compare with each gate request's module (or core)")
    judged.add_argument("--module", help="compare with this module")
    judged.add_argument("--core-file", help="with --core: compare with this core")
    ap.add_argument("--smolfile", default=str(SMOLFILE), help=argparse.SUPPRESS)
    ap.add_argument("--root-cache", default=str(ROOT_CACHE), help=argparse.SUPPRESS)
    args = ap.parse_args(argv)
    if args.core_file and not args.core or args.module and args.core:
        ap.error("--core-file goes with --core, --module without it")
    if (args.image or args.datakit) and not args.core:
        ap.error("--image and --datakit go with --core")
    try:
        return run(args)
    except Refused as err:
        print(f"headbuild: refused: {err}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
