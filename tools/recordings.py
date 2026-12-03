"""The presentation recordings of reference/presentation/ live outside git, as GitHub release assets named by their sha256.

    uv run tools/recordings.py fetch    # download what the manifest names and the tree lacks, verify, place
    uv run tools/recordings.py check    # exit 1 and name the first file that is missing or differs from the manifest
    uv run tools/recordings.py push     # upload the recordings that changed as one new release, rewrite their manifest lines
    uv run tools/recordings.py exist    # exit 1 unless no recording is tracked by git and every asset the manifest names exists

The manifest (reference/recordings.txt) holds one line per recording: sha256, size, path and the tag of the release that
holds it, sorted by path. A release holds the files one regeneration changed, each an asset named by the sha256 of its file,
and its tag is `recordings-<hash of those hashes>` (releases made before #1535 are `recordings-<first two hex digits of the
file's sha256>`). A release is never overwritten or deleted, so any old commit's manifest still resolves. Every new tag points
at ANCHOR, a commit no branch contains, so an ordinary fetch does not bring the tags along. Downloads go through a cache shared
by every worktree (BT_RECORDINGS_CACHE, default ~/.cache/bt-recordings), by hash. Standard library only.

`push` uploads through the bwai sandbox's append-only `gh-release` on a host that has it on PATH, and through nothing else
there: its refusal is an error. On a host without it, `push` uploads with `gh` and only ever adds: it makes a release the tag
lacks and uploads the assets a release lacks, and never edits or deletes a release or an asset.
"""

import argparse
import concurrent.futures
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parent.parent
MANIFEST = "reference/recordings.txt"
TREE = "reference/presentation"
REPO = os.environ.get("BT_RECORDINGS_REPO", "ozgb/byte-tactics-moddable")
CACHE_ENV = "BT_RECORDINGS_CACHE"
RELEASE_PREFIX = "recordings-"
ANCHOR = "91539fef3b5f0f3f63c71671a42e4323131d9bdc"
TAG_DIGITS = 16
ASSETS_PER_RELEASE = 1000
FILES_PER_CALL = 50
FETCH_COMMAND = "uv run tools/recordings.py fetch"
PUSH_COMMAND = "uv run tools/recordings.py push"
WORKERS = 8
TRIES = 3
WRAPPER = "gh-release"
GH = "gh"
THROUGH = {WRAPPER: "through gh-release", GH: "with gh, as gh-release is not on PATH"}

Local = tuple[str, int, str]
Entry = tuple[str, int, str, str]
SHA_PATTERN = re.compile(r"[0-9a-f]{64}")
TAG_PATTERN = re.compile(RELEASE_PREFIX + r"[0-9a-f]+")


class Error(Exception):
    pass


def cache_dir() -> Path:
    return Path(os.environ.get(CACHE_ENV) or Path.home() / ".cache" / "bt-recordings")


def release_tag(shas) -> str:
    """The tag of the release that holds the assets `shas`, taken from the hashes alone."""
    listed = "".join(f"{sha}\n" for sha in sorted(set(shas)))
    return RELEASE_PREFIX + hashlib.sha256(listed.encode()).hexdigest()[:TAG_DIGITS]


def asset_url(sha: str, tag: str, repo: str = REPO) -> str:
    return f"https://github.com/{repo}/releases/download/{tag}/{sha}"


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def safe_path(path: str) -> bool:
    """Whether `path` is a normalised relative path of a file in a directory under reference/presentation/ that a manifest line can hold: printable, with no space."""
    parts = PurePosixPath(path).parts
    return path.isprintable() and " " not in path and "\\" not in path and path == "/".join(parts) and parts[:-1][:2] == ("reference", "presentation") and len(parts) > 3 \
        and all(part not in ("", ".", "..") for part in parts)


def read_manifest(root: Path = ROOT) -> list[Entry]:
    """The (sha256, size, path, release tag) of each line of the manifest, in file order."""
    path = root / MANIFEST
    if not path.is_file():
        raise Error(f"{MANIFEST} is missing")
    return parse_manifest(path.read_text())


def parse_manifest(text: str) -> list[Entry]:
    entries = []
    for number, line in enumerate(text.splitlines(), 1):
        if not line.strip():
            continue
        parts = line.split()
        if len(parts) != 4 or not SHA_PATTERN.fullmatch(parts[0]) or not parts[1].isdigit() or not safe_path(parts[2]) \
                or not TAG_PATTERN.fullmatch(parts[3]):
            raise Error(f"{MANIFEST} line {number}: expected `<sha256 in lowercase hex> <size> {TREE}/<path without ..> {RELEASE_PREFIX}<hex>`")
        entries.append((parts[0], int(parts[1]), parts[2], parts[3]))
    return entries


def write_manifest(entries: list[Entry], root: Path = ROOT) -> None:
    lines = [f"{sha}  {size}  {path}  {tag}\n" for sha, size, path, tag in sorted(entries, key=lambda e: e[2])]
    (root / MANIFEST).write_text("".join(lines), newline="\n")


def problems(root: Path = ROOT) -> list[str]:
    """One line for each file the manifest names that is missing or differs, in manifest order."""
    found = []
    for sha, size, path, _ in read_manifest(root):
        file = root / path
        if not file.is_file():
            found.append(f"{path} is missing")
        elif file.stat().st_size != size or sha256_of(file) != sha:
            found.append(f"{path} differs from {MANIFEST}")
    return found


def require(root: Path = ROOT) -> None:
    """Raise Error naming the first recording that is missing or differs from the manifest, with the command that fixes it."""
    found = problems(root)
    if found:
        extra = f" (and {len(found) - 1} more)" if len(found) > 1 else ""
        raise Error(f"{found[0]}{extra}: run `{FETCH_COMMAND}` to restore them, or `{PUSH_COMMAND}` if you regenerated them")


_checked: set[Path] = set()


def require_once(root: Path = ROOT) -> None:
    """require(), once per process; a reader that opens recordings calls it before the first."""
    if root not in _checked:
        require(root)
        _checked.add(root)


def require_or_exit(root: Path = ROOT) -> None:
    try:
        require_once(root)
    except Error as e:
        sys.exit(str(e))


def download(sha: str, size: int, tag: str, dest: Path, repo: str = REPO) -> None:
    url = asset_url(sha, tag, repo)
    last: Exception | None = None
    for _ in range(TRIES):
        partial = dest.with_name(dest.name + f".{os.getpid()}.part")
        try:
            with urllib.request.urlopen(url, timeout=120) as response, partial.open("wb") as out:
                shutil.copyfileobj(response, out)
            if partial.stat().st_size != size or sha256_of(partial) != sha:
                raise Error(f"{url}: the download is not the file the manifest names")
            partial.replace(dest)
            return
        except (OSError, Error) as e:
            last = e
        finally:
            partial.unlink(missing_ok=True)
    raise Error(f"cannot download {url}: {last}")


def unpushed(root: Path, entries: list[Entry], cache: Path) -> list[str]:
    """The files under reference/presentation/ the manifest does not name, or names with another hash, whose hash the cache has never held: what a regeneration leaves until `push` (a file from an earlier fetch or push is in the cache)."""
    want = {path: sha for sha, _, path, _ in entries}
    found = []
    for file in sorted((root / TREE).rglob("*")) if (root / TREE).is_dir() else []:
        path = file.relative_to(root).as_posix()
        if not file.is_file() or want.get(path) == sha256_of(file):
            continue
        if not (cache / sha256_of(file)).is_file():
            found.append(path)
    return found


def prune_empty_dirs(root: Path) -> None:
    for directory in sorted((p for p in (root / TREE).rglob("*") if p.is_dir()), reverse=True):
        if not any(directory.iterdir()):
            directory.rmdir()


def fetch(root: Path = ROOT, cache: Path | None = None, repo: str = REPO, force: bool = False) -> tuple[int, int]:
    """Place every recording the manifest names, downloading what the cache lacks; (placed, downloaded).

    A file under reference/presentation/ that differs from the manifest or is not named in it is replaced or removed when
    its hash is in the cache (an earlier fetch or push placed it); any other is a regeneration not yet pushed, which is kept
    and stops the fetch unless `force` replaces or removes it."""
    cache = cache or cache_dir()
    cache.mkdir(parents=True, exist_ok=True)
    entries = read_manifest(root)
    stale = unpushed(root, entries, cache)
    if stale and not force:
        extra = f" (and {len(stale) - 1} more)" if len(stale) > 1 else ""
        raise Error(f"{stale[0]}{extra} is not in {MANIFEST} or the cache and differs from what the manifest names (a regeneration?): run `{PUSH_COMMAND}` to keep it, or `{FETCH_COMMAND} --force` to discard it")
    wanted = {path for _, _, path, _ in entries}
    for file in sorted((root / TREE).rglob("*")) if (root / TREE).is_dir() else []:
        path = file.relative_to(root).as_posix()
        if file.is_file() and path not in wanted:
            file.unlink()
    missing = {}
    for sha, size, _, tag in entries:
        cached = cache / sha
        if not (cached.is_file() and cached.stat().st_size == size and sha256_of(cached) == sha):
            missing[sha] = size, tag
    with concurrent.futures.ThreadPoolExecutor(max_workers=WORKERS) as pool:
        for future in [pool.submit(download, sha, size, tag, cache / sha, repo) for sha, (size, tag) in missing.items()]:
            future.result()
    placed = 0
    for sha, size, path, _ in entries:
        file = root / path
        if file.is_file() and file.stat().st_size == size and sha256_of(file) == sha:
            continue
        file.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(cache / sha, file)
        placed += 1
    prune_empty_dirs(root)
    return placed, len(missing)


def local_recordings(root: Path = ROOT) -> list[Local]:
    base = root / TREE
    files = sorted(p for p in base.rglob("*") if p.is_file()) if base.is_dir() else []
    return [(sha256_of(p), p.stat().st_size, p.relative_to(root).as_posix()) for p in files]


def uploader() -> str:
    """The command `push` uploads with on this host: gh-release when it is on PATH, else gh."""
    for command in (WRAPPER, GH):
        if shutil.which(command):
            return command
    raise Error("neither gh-release nor gh is on PATH: `push` uploads through the bwai sandbox's append-only `gh-release`, "
                "or with `gh` on a host without it")


def run_uploader(root: Path, command: str, args: tuple[str, ...]) -> subprocess.CompletedProcess:
    try:
        return subprocess.run([command, *args], cwd=root, capture_output=True, text=True)
    except OSError as e:
        raise Error(f"cannot run {command}: {e}")


def gh_release(root: Path, *args: str) -> subprocess.CompletedProcess:
    return run_uploader(root, WRAPPER, args)


def gh(root: Path, *args: str) -> subprocess.CompletedProcess:
    return run_uploader(root, GH, args)


def asset_exists(sha: str, tag: str, repo: str = REPO) -> bool:
    url = asset_url(sha, tag, repo)
    request = urllib.request.Request(url, method="HEAD")
    for _ in range(TRIES):
        try:
            with urllib.request.urlopen(request, timeout=60):
                return True
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return False
        except OSError:
            pass
    raise Error(f"cannot reach {url}")


def present(assets: list[tuple[str, str]], repo: str = REPO) -> list[bool]:
    """Whether each (sha256, release tag) of `assets` is in the store."""
    with concurrent.futures.ThreadPoolExecutor(max_workers=WORKERS) as pool:
        return list(pool.map(lambda asset: asset_exists(*asset, repo), assets))


def add_assets(root: Path, tag: str, files: list[str], repo: str = REPO) -> subprocess.CompletedProcess:
    return gh_release(root, "-R", repo, "add", tag, "--by-hash", "--target", ANCHOR, *files)


def upload_through_wrapper(root: Path, tag: str, stage: Path, shas: list[str], repo: str) -> int:
    """Add the staged files `shas` to the release `tag` through gh-release; the number added. The store is asked what it holds
    only after a refused call, which then repeats without those, so that a push which stopped half way can run again."""
    added = 0
    for start in range(0, len(shas), FILES_PER_CALL):
        batch = shas[start:start + FILES_PER_CALL]
        result = add_assets(root, tag, [str(stage / sha) for sha in batch], repo)
        if result.returncode != 0:
            missing = [sha for sha, there in zip(batch, present([(sha, tag) for sha in batch], repo)) if not there]
            if 0 < len(missing) < len(batch):
                result = add_assets(root, tag, [str(stage / sha) for sha in missing], repo)
            if missing and result.returncode != 0:
                raise Error(f"gh-release add {tag}: {result.stderr.strip()}")
            batch = missing
        added += len(batch)
    return added


def release_assets(root: Path, tag: str, repo: str = REPO) -> dict[str, tuple[int, str]] | None:
    """The (size, state) of each asset of the release `tag` by name, as gh reports them; None when the tag has no release."""
    result = gh(root, "release", "view", tag, "-R", repo, "--json", "assets,isDraft")
    if result.returncode != 0:
        if "release not found" in result.stderr:
            return None
        raise Error(f"gh release view {tag}: {result.stderr.strip()}")
    release = json.loads(result.stdout)
    if release["isDraft"]:
        raise Error(f"release {tag} is a draft, which nobody can download from, and `push` never edits a release: "
                    "ask the repository's owner to publish or delete it")
    return {asset["name"]: (asset["size"], asset["state"]) for asset in release["assets"]}


def ensure_release(root: Path, tag: str, repo: str = REPO) -> dict[str, tuple[int, str]]:
    """The assets of the release `tag`, which gh makes on ANCHOR, as gh-release would, when the tag has none."""
    assets = release_assets(root, tag, repo)
    if assets is not None:
        return assets
    result = gh(root, "release", "create", tag, "-R", repo, "--target", ANCHOR, "--title", tag, "--notes", "", "--latest=false")
    assets = {} if result.returncode == 0 else release_assets(root, tag, repo)
    if assets is None:
        raise Error(f"gh release create {tag}: {result.stderr.strip()}")
    return assets


def lacking(assets: dict[str, tuple[int, str]], tag: str, stage: Path, shas: list[str]) -> list[str]:
    """Those of `shas` that `assets` lack; one they hold unfinished, or with another size than the staged file, is an error."""
    for sha in shas:
        if sha not in assets:
            continue
        size, state = assets[sha]
        want = (stage / sha).stat().st_size
        if size != want or state != "uploaded":
            raise Error(f"release {tag} holds asset {sha} with size {size} in state `{state}`, and the file's size is {want}: "
                        "`push` never replaces or deletes an asset: ask the repository's owner to look at it")
    return [sha for sha in shas if sha not in assets]


def gh_add(root: Path, tag: str, stage: Path, shas: list[str], repo: str) -> subprocess.CompletedProcess:
    return gh(root, "release", "upload", tag, "-R", repo, *((stage / sha).relative_to(root).as_posix() for sha in shas))


def upload_with_gh(root: Path, tag: str, stage: Path, shas: list[str], repo: str) -> int:
    """Add to the release `tag` with gh those of the staged files `shas` it lacks, never with --clobber; the number added."""
    missing = lacking(ensure_release(root, tag, repo), tag, stage, shas)
    for start in range(0, len(missing), FILES_PER_CALL):
        batch = missing[start:start + FILES_PER_CALL]
        result = gh_add(root, tag, stage, batch, repo)
        if result.returncode != 0:
            left = lacking(release_assets(root, tag, repo) or {}, tag, stage, batch)
            if 0 < len(left) < len(batch):
                result = gh_add(root, tag, stage, left, repo)
            if left and result.returncode != 0:
                raise Error(f"gh release upload {tag}: {result.stderr.strip()}")
    return len(missing)


def upload(root: Path, tag: str, files: dict[str, Path], repo: str = REPO) -> int:
    """Add `files` (by sha256) to the release `tag` from copies named by hash, by the path this host takes; the number added."""
    send = {WRAPPER: upload_through_wrapper, GH: upload_with_gh}[uploader()]
    (root / "build").mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="recordings-push-", dir=root / "build") as stage:
        os.chmod(stage, 0o755)
        for sha, path in files.items():
            shutil.copyfile(path, Path(stage) / sha)
            os.chmod(Path(stage) / sha, 0o644)
            if sha256_of(Path(stage) / sha) != sha:
                raise Error(f"{path.relative_to(root).as_posix()} changed while it was being pushed: run `{PUSH_COMMAND}` again")
        return send(root, tag, Path(stage), sorted(files), repo)


def push(root: Path = ROOT, repo: str = REPO) -> tuple[int, int, list[str]]:
    """Upload the recordings the manifest does not name as one new release (more only past ASSETS_PER_RELEASE) and rewrite
    their lines from the files on disk; (recordings, uploaded, the tags of the new releases).

    A line whose file is unchanged, or holds bytes another line names, keeps that line's release."""
    local = local_recordings(root)
    if not local:
        raise Error(f"no recordings under {TREE}")
    unnameable = [path for _, _, path in local if not safe_path(path)]
    if unnameable:
        extra = f" (and {len(unnameable) - 1} more)" if len(unnameable) > 1 else ""
        raise Error(f"{unnameable[0]!r}{extra}: {MANIFEST} cannot name this file (a recording lies in a directory under {TREE}/, "
                    "its path printable and with no space): move or delete it, nothing was uploaded")
    before = read_manifest(root)
    kept = {(sha, path): tag for sha, _, path, tag in before}
    named = {sha: tag for sha, _, _, tag in before}
    changed = {sha: root / path for sha, _, path in local if sha not in named}
    shas = sorted(changed)
    uploaded = 0
    tags = []
    for start in range(0, len(shas), ASSETS_PER_RELEASE):
        group = shas[start:start + ASSETS_PER_RELEASE]
        tag = release_tag(group)
        uploaded += upload(root, tag, {sha: changed[sha] for sha in group}, repo)
        named.update((sha, tag) for sha in group)
        tags.append(tag)
    cache = cache_dir()
    cache.mkdir(parents=True, exist_ok=True)
    for sha, _, path in local:
        if not (cache / sha).is_file():
            shutil.copyfile(root / path, cache / sha)
    entries = [(sha, size, path, kept.get((sha, path)) or named[sha]) for sha, size, path in local]
    if sorted(entries) != sorted(before):
        write_manifest(entries, root)
    return len(entries), uploaded, tags


def tracked_recordings(root: Path = ROOT) -> list[str]:
    out = subprocess.run(["git", "ls-files", "--", TREE], cwd=root, capture_output=True, text=True, check=True)
    return out.stdout.splitlines()


def exist(root: Path = ROOT, repo: str = REPO) -> list[str]:
    """What is wrong with the store: a tracked recording, or an asset the manifest names that was not uploaded."""
    found = [f"{path} is tracked by git: recordings live in the release store" for path in tracked_recordings(root)]
    paths = {}
    for sha, _, path, tag in read_manifest(root):
        paths.setdefault((sha, tag), path)
    assets = sorted(paths)
    found += [f"{paths[sha, tag]}: asset {sha} is not in release {tag}: restore {MANIFEST} from origin/moddable and run `{PUSH_COMMAND}`"
              for (sha, tag), there in zip(assets, present(assets, repo)) if not there]
    return found


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("command", choices=("fetch", "check", "push", "exist"))
    parser.add_argument("--force", action="store_true", help="fetch: discard files that differ from the manifest")
    args = parser.parse_args()
    command = args.command
    try:
        if command == "fetch":
            placed, downloaded = fetch(force=args.force)
            print(f"{placed} recordings placed, {downloaded} downloaded")
        elif command == "check":
            require()
            print(f"{len(read_manifest())} recordings match {MANIFEST}")
        elif command == "push":
            before = read_manifest()
            total, uploaded, tags = push()
            if read_manifest() == before:
                print(f"{total} recordings match {MANIFEST}: nothing to push")
            else:
                releases = f" to {', '.join(tags)} {THROUGH[uploader()]}" if tags else ""
                gone = len({e[2] for e in before} - {e[2] for e in read_manifest()})
                removed = f", {gone} lines removed for files that are gone" if gone else ""
                print(f"{total} recordings in {MANIFEST}, {uploaded} uploaded{releases}{removed}: commit the manifest")
        else:
            found = exist()
            for line in found:
                print(line)
            if found:
                return 1
            print(f"{len(read_manifest())} recordings: none tracked, every asset exists")
    except Error as e:
        print(e, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
