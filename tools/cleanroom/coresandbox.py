"""Run an untrusted core in a microVM of the clean-room image: one shared directory, no network.

    with Sandbox(image, share) as box:
        subprocess.run([*box.prefix(), "/path/in/share/core", ...])

The machine has no network device and one mount, `share`, read-write at the same absolute path
inside, so a path means the same on both sides. The share follows the mount rules of launch.py: it
is not, does not contain and does not lie inside this repository (except under build/scratch), and
overlaps no forbidden home path. With a `game_dir` (the core gate's raster and play groups) the retail game directory is the one
other mount, read-only at `GUEST_GAME`, for this machine alone; it is checked apart (`check_game`): the existing
directory, no colon in its path, neither holding nor inside this repository, the share or a forbidden home path, except
that it may be `~/.ta` or inside it. A refusal raises SandboxRefused before or instead of running anything.
"""

import json
import os
import struct
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import launch

GUEST_GAME = "/game"
ELF_MAGIC = b"\x7fELF"
ELFCLASS64 = 2
ELFDATA2LSB = 1
ET_EXEC = 2
ET_DYN = 3
EM_X86_64 = 62
NET_FLAGS = (
    "--net", "--dns", "--guest-subnet", "--network", "--allow-cidr", "--deny-cidr", "--allow-udp", "--allow-host",
    "--allow-host-pattern", "--credential", "--outbound-localhost-only", "--block-private", "--allow-private",
    "--use-host-proxy", "--port", "-p", "--expose-socket", "--mount-socket", "--docker-socket", "--net-backend",
)
GRANT_FLAGS = (*launch.FORBIDDEN_FLAGS, "--secret-env", "--secret-file", "--secret-keychain", "--gpu", "--cuda", "--disk")


class SandboxRefused(Exception):
    pass


def is_core_executable(path):
    """Return None when the file is an x86_64 Linux ELF executable, else the reason it is not."""
    try:
        with open(path, "rb") as f:
            head = f.read(20)
    except OSError as err:
        return f"cannot read {path}: {err.strerror}"
    if len(head) < 20 or head[:4] != ELF_MAGIC:
        return "not an ELF file"
    if head[4] != ELFCLASS64:
        return "not a 64-bit ELF file"
    if head[5] != ELFDATA2LSB:
        return "not a little-endian ELF file"
    kind, machine = struct.unpack_from("<HH", head, 16)
    if machine != EM_X86_64:
        return f"not an x86_64 ELF file (e_machine {machine})"
    if kind not in (ET_EXEC, ET_DYN):
        return f"not an executable (e_type {kind})"
    return None


def create_argv(name, image, share, smolvm=launch.SMOLVM, cpus=4, mem=4096, game_dir=None):
    """Return the `smolvm machine create` argv of a core sandbox: the share at its own path, and the game directory read-only at `GUEST_GAME`."""
    argv = [
        str(smolvm), "machine", "create", "--name", name, "--from", str(image),
        "--cpus", str(cpus), "--mem", str(mem),
        "-v", f"{share}:{share}",
    ]
    if game_dir is not None:
        argv += ["-v", f"{game_dir}:{GUEST_GAME}:ro"]
    return argv


def check_argv(argv, share, game_dir=None):
    """Raise SandboxRefused unless a create argv has no network or grant flag and exactly the share mount, and the game directory read-only when given."""
    for flag in (*GRANT_FLAGS, *NET_FLAGS):
        if flag in argv:
            raise SandboxRefused(f"forbidden flag {flag}")
    mounts = [argv[i + 1] for i, a in enumerate(argv) if a in ("-v", "--volume")]
    want = [f"{share}:{share}"] + ([f"{game_dir}:{GUEST_GAME}:ro"] if game_dir is not None else [])
    if mounts != want:
        raise SandboxRefused(f"unexpected mounts: {mounts}")


class Sandbox:
    """A started machine of the clean-room image with `share` mounted and no network; deleted on exit."""

    def __init__(self, image, share, smolvm=launch.SMOLVM, runner=subprocess.run, game_dir=None):
        self.image = Path(image)
        self.share = Path(share)
        self.game_dir = Path(game_dir) if game_dir is not None else None
        self.smolvm = Path(smolvm)
        self.runner = runner
        self.name = f"core-{os.getpid()}-{os.urandom(3).hex()}"
        self.created = False

    @property
    def core_game_dir(self):
        """The game directory as the core sees it: a fixed path, since the guest cannot restore a mount whose path holds a space."""
        return Path(GUEST_GAME) if self.game_dir is not None else None

    def run(self, *args):
        return self.runner([str(self.smolvm), *args], capture_output=True, text=True)

    def check_share(self):
        if ":" in str(self.share):
            raise SandboxRefused(f"share {self.share} has a colon in its path")
        home = Path.home()
        roots = launch.repo_roots()
        config_dir = launch.claude_config_dir(os.environ)
        try:
            share = launch.check_mount(self.share, "share", roots, home / ".nohome", config_dir=config_dir)
            for bad in launch.forbidden_paths(home, config_dir):
                if bad != home / "source" / "repos" and (launch.inside(share, bad) or launch.inside(bad, share)):
                    raise launch.Refusal(f"share {share} overlaps {bad}")
            repos = home / "source" / "repos"
            if launch.inside(share, repos) and not any(launch.inside(share, r / "build" / "scratch") for r in roots):
                raise launch.Refusal(f"share {share} is inside {repos}, outside build/scratch of a worktree")
            if launch.inside(repos, share):
                raise launch.Refusal(f"share {share} contains {repos}")
        except launch.Refusal as err:
            raise SandboxRefused(str(err)) from err
        return share

    def check_game(self, share):
        """The resolved game directory, or SandboxRefused (see the module text)."""
        if ":" in str(self.game_dir):
            raise SandboxRefused(f"game directory {self.game_dir} has a colon in its path")
        if not self.game_dir.is_dir():
            raise SandboxRefused(f"game directory {self.game_dir} is not a directory")
        game = self.game_dir.resolve()
        home = Path.home()
        if launch.inside(game, share) or launch.inside(share, game):
            raise SandboxRefused(f"game directory {game} overlaps the share {share}")
        for root in launch.repo_roots():
            if launch.inside(game, root) or launch.inside(root, game):
                raise SandboxRefused(f"game directory {game} overlaps the repository {root}")
        for bad in launch.forbidden_paths(home, launch.claude_config_dir(os.environ)):
            if launch.inside(game, home / ".ta") and bad == home / ".ta":
                continue
            if launch.inside(game, bad) or launch.inside(bad, game):
                raise SandboxRefused(f"game directory {game} overlaps {bad}")
        return game

    def has_network(self):
        listing = self.run("machine", "ls", "--json").stdout
        try:
            machines = json.loads(listing)
        except ValueError as err:
            raise SandboxRefused(f"cannot read the machine list: {err}") from err
        return any(m.get("name") == self.name and m.get("network") for m in machines)

    def __enter__(self):
        share = self.check_share()
        self.share = share
        if self.game_dir is not None:
            self.game_dir = self.check_game(share)
        if not self.image.is_file():
            raise SandboxRefused(f"image {self.image} does not exist")
        argv = create_argv(self.name, self.image, share, self.smolvm, game_dir=self.game_dir)
        check_argv(argv, share, self.game_dir)
        try:
            created = self.runner(argv, capture_output=True, text=True)
            self.created = True
            if created.returncode:
                raise SandboxRefused(f"machine create failed: {(created.stderr or '').strip()}")
            self.run("machine", "update", "--name", self.name, "--no-net")
            if self.has_network():
                raise SandboxRefused(f"machine {self.name} still has a network after --no-net")
            started = self.run("machine", "start", "--name", self.name)
            if started.returncode:
                raise SandboxRefused(f"machine start failed: {(started.stderr or '').strip()}")
        except BaseException:
            self.close()
            raise
        return self

    def prefix(self):
        """Return the argv prefix that runs a command inside the machine."""
        return [str(self.smolvm), "machine", "exec", "--name", self.name, "--"]

    def close(self):
        if self.created:
            self.created = False
            self.run("machine", "stop", "--name", self.name)
            self.run("machine", "delete", "--name", self.name, "--force")

    def __exit__(self, *exc):
        self.close()
        return False
