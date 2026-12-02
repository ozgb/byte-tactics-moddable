"""The presentation recordings of reference/presentation/ live outside git, as GitHub release assets named by their sha256.

    uv run tools/recordings.py fetch    # download what the manifest names and the tree lacks, verify, place
    uv run tools/recordings.py check    # exit 1 and name the first file that is missing or differs from the manifest
    uv run tools/recordings.py push     # upload each local recording the store lacks, rewrite the manifest
    uv run tools/recordings.py exist    # exit 1 unless no recording is tracked by git and every asset the manifest names exists

The manifest (reference/recordings.txt) holds one line per recording: sha256, size and path, sorted by path. An asset is
named by the sha256 of its file and lives in the release `recordings-<first two hex digits>` (a release holds at most 1000
assets), so an asset never changes and any old commit's manifest still resolves. Downloads go through a cache shared by
every worktree (BT_RECORDINGS_CACHE, default ~/.cache/bt-recordings), by hash. Standard library only; `push` needs `gh`.
"""

import argparse
import concurrent.futures
import hashlib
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
FETCH_COMMAND = "uv run tools/recordings.py fetch"
PUSH_COMMAND = "uv run tools/recordings.py push"
WORKERS = 8
TRIES = 3

Entry = tuple[str, int, str]
SHA_PATTERN = re.compile(r"[0-9a-f]{64}")


class Error(Exception):
    pass


def cache_dir() -> Path:
    return Path(os.environ.get(CACHE_ENV) or Path.home() / ".cache" / "bt-recordings")


def release_tag(sha: str) -> str:
    return RELEASE_PREFIX + sha[:2]


def asset_url(sha: str, repo: str = REPO) -> str:
    return f"https://github.com/{repo}/releases/download/{release_tag(sha)}/{sha}"


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def safe_path(path: str) -> bool:
    """Whether `path` is a normalised relative path of a file under reference/presentation/."""
    parts = PurePosixPath(path).parts
    return "\\" not in path and path == "/".join(parts) and parts[:-1][:2] == ("reference", "presentation") and len(parts) > 3 \
        and all(part not in ("", ".", "..") for part in parts)


def read_manifest(root: Path = ROOT) -> list[Entry]:
    """The (sha256, size, path) of each line of the manifest, in file order."""
    path = root / MANIFEST
    if not path.is_file():
        raise Error(f"{MANIFEST} is missing")
    return parse_manifest(path.read_text())


def parse_manifest(text: str) -> list[Entry]:
    entries = []
    for number, line in enumerate(text.splitlines(), 1):
        if not line.strip():
            continue
        parts = line.split(None, 2)
        if len(parts) != 3 or not SHA_PATTERN.fullmatch(parts[0]) or not parts[1].isdigit() or not safe_path(parts[2]):
            raise Error(f"{MANIFEST} line {number}: expected `<sha256 in lowercase hex> <size> {TREE}/<path without ..>`")
        entries.append((parts[0], int(parts[1]), parts[2]))
    return entries


def write_manifest(entries: list[Entry], root: Path = ROOT) -> None:
    lines = [f"{sha}  {size}  {path}\n" for sha, size, path in sorted(entries, key=lambda e: e[2])]
    (root / MANIFEST).write_text("".join(lines), newline="\n")


def problems(root: Path = ROOT) -> list[str]:
    """One line for each file the manifest names that is missing or differs, in manifest order."""
    found = []
    for sha, size, path in read_manifest(root):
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


def download(sha: str, size: int, dest: Path, repo: str = REPO) -> None:
    url = asset_url(sha, repo)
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
    want = {path: (sha, size) for sha, size, path in entries}
    found = []
    for file in sorted((root / TREE).rglob("*")) if (root / TREE).is_dir() else []:
        path = file.relative_to(root).as_posix()
        if not file.is_file() or (path in want and want[path][0] == sha256_of(file)):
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
    wanted = {path for _, _, path in entries}
    for file in sorted((root / TREE).rglob("*")) if (root / TREE).is_dir() else []:
        path = file.relative_to(root).as_posix()
        if file.is_file() and path not in wanted:
            file.unlink()
    missing = {}
    for sha, size, _ in entries:
        cached = cache / sha
        if not (cached.is_file() and cached.stat().st_size == size and sha256_of(cached) == sha):
            missing[sha] = size
    with concurrent.futures.ThreadPoolExecutor(max_workers=WORKERS) as pool:
        for future in [pool.submit(download, sha, size, cache / sha, repo) for sha, size in missing.items()]:
            future.result()
    placed = 0
    for sha, size, path in entries:
        file = root / path
        if file.is_file() and file.stat().st_size == size and sha256_of(file) == sha:
            continue
        file.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(cache / sha, file)
        placed += 1
    prune_empty_dirs(root)
    return placed, len(missing)


def local_recordings(root: Path = ROOT) -> list[Entry]:
    base = root / TREE
    files = sorted(p for p in base.rglob("*") if p.is_file()) if base.is_dir() else []
    return [(sha256_of(p), p.stat().st_size, p.relative_to(root).as_posix()) for p in files]


def gh(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["gh", *args], capture_output=True, text=True)


def release_assets(tag: str, repo: str = REPO) -> set[str] | None:
    """The asset names of the release `tag`, or None when it does not exist."""
    result = gh("release", "view", tag, "--repo", repo, "--json", "assets", "--jq", ".assets[].name")
    if result.returncode == 0:
        return set(result.stdout.split())
    if "not found" in result.stderr.lower():
        return None
    raise Error(f"gh release view {tag}: {result.stderr.strip()}")


def push(root: Path = ROOT, repo: str = REPO) -> tuple[int, int]:
    """Upload each local recording the release store lacks and rewrite the manifest from the files on disk; (recordings, uploaded)."""
    entries = local_recordings(root)
    if not entries:
        raise Error(f"no recordings under {TREE}")
    by_release: dict[str, dict[str, Path]] = {}
    for sha, _, path in entries:
        by_release.setdefault(release_tag(sha), {})[sha] = root / path
    uploaded = 0
    for tag, files in sorted(by_release.items()):
        have = release_assets(tag, repo)
        if have is None:
            created = gh("release", "create", tag, "--repo", repo, "--title", tag, "--latest=false",
                         "--notes", "Presentation recordings, each named by its sha256 (tools/recordings.py). Never delete an asset.")
            if created.returncode != 0 and "already exists" not in created.stderr:
                raise Error(f"gh release create {tag}: {created.stderr.strip()}")
            have = release_assets(tag, repo) or set()
        todo = {sha: path for sha, path in files.items() if sha not in have}
        if not todo:
            continue
        with tempfile.TemporaryDirectory() as stage:
            staged = []
            for sha, path in todo.items():
                shutil.copyfile(path, Path(stage) / sha)
                if sha256_of(Path(stage) / sha) != sha:
                    raise Error(f"{path.relative_to(root).as_posix()} changed while it was being pushed: run `{PUSH_COMMAND}` again")
                staged.append(str(Path(stage) / sha))
            result = gh("release", "upload", tag, "--repo", repo, *staged)
        if result.returncode != 0 and not set(todo) <= (release_assets(tag, repo) or set()):
            raise Error(f"gh release upload {tag}: {result.stderr.strip()}")
        uploaded += len(todo)
    cache = cache_dir()
    cache.mkdir(parents=True, exist_ok=True)
    for sha, _, path in entries:
        if not (cache / sha).is_file():
            shutil.copyfile(root / path, cache / sha)
    write_manifest(entries, root)
    return len(entries), uploaded


def tracked_recordings(root: Path = ROOT) -> list[str]:
    out = subprocess.run(["git", "ls-files", "--", TREE], cwd=root, capture_output=True, text=True, check=True)
    return out.stdout.splitlines()


def asset_exists(sha: str, repo: str = REPO) -> bool:
    request = urllib.request.Request(asset_url(sha, repo), method="HEAD")
    for _ in range(TRIES):
        try:
            with urllib.request.urlopen(request, timeout=60):
                return True
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return False
        except OSError:
            pass
    raise Error(f"cannot reach {asset_url(sha, repo)}")


def exist(root: Path = ROOT, repo: str = REPO) -> list[str]:
    """What is wrong with the store: a tracked recording, or an asset the manifest names that was not uploaded."""
    found = [f"{path} is tracked by git: recordings live in the release store" for path in tracked_recordings(root)]
    shas = sorted({sha for sha, _, _ in read_manifest(root)})
    with concurrent.futures.ThreadPoolExecutor(max_workers=WORKERS) as pool:
        present = list(pool.map(lambda sha: asset_exists(sha, repo), shas))
    paths = {}
    for sha, _, path in read_manifest(root):
        paths.setdefault(sha, path)
    found += [f"{paths[sha]}: asset {sha} is not in release {release_tag(sha)}: run `{PUSH_COMMAND}`" for sha, ok in zip(shas, present) if not ok]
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
            total, uploaded = push()
            print(f"{total} recordings in {MANIFEST}, {uploaded} uploaded: commit the manifest")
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
