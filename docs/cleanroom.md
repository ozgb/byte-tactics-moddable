# Clean-room sandbox

Implementer agents for the clean-room engine (#180) run in a microVM that can't reach this
repository. The tooling is in `tools/cleanroom/` and runs on the host, outside the VM.

## Host setup

- smolvm 1.33.0, a user install at `~/.local/bin/smolvm` (no sudo; `sudo` in the agent containers
  needs a password, so nothing here may depend on it). Check with `smolvm --version`.
- `/dev/kvm` readable and writable by your user.
- bubblewrap (`bwrap`, 0.8 or later) with unprivileged user namespaces allowed, one nested in another, a tmpfs mountable
  inside them, and `prlimit` in `/usr/bin` (a stand-in command must run through all of it, as the gate checks before it runs
  a module). Linux 5.14 or later, so that the process limit counts only the contained processes. Without it the gate refuses
  the module: every module gate and presentation gate request fails with `reason: host-runtime` and runs nothing.
- `uv`, and `git` on the host. Nothing is installed on the host for the VM's toolchain.
- A `wine` that can make a win64 prefix (a wow64 build), first on `PATH`: the broker's gate requests run it, and
  `launch.py` forces `WINEARCH=win64` for the broker. On a host whose default `wine` is a 32-bit loader only, every gate
  request fails with `reason: host-runtime`. To tell, run `WINEARCH=win64 WINEPREFIX=$(mktemp -d) wine wineboot`: a
  32-bit loader fails it. Put a wow64 `wine` first (for example `PATH=/usr/bin:$PATH`) and give the broker a fresh
  `WINEPREFIX` of its own. A prefix first made as 32-bit fails under `WINEARCH=win64` with "wine: WINEARCH set to win64
  but '<prefix>' is a 32-bit installation", so on such a host do not `export WINEARCH=win64` for replays that use a prefix
  made without it; use a fresh prefix.

## Build the image

```sh
tools/cleanroom/build-image.sh build/scratch/cleanroom-image
```

`Smolfile` pins the base (`alpine:3.22` by its index digest), Rust 1.100.1 (the version of this repository's CI and of btm's),
wasm-tools 1.262.0 (a release tarball checked against its sha256), `wasm-ld` 22.1.8, the Lua module's toolchain (below) and
Claude Code 2.1.311 (npm).
Rust comes from the official standalone tarballs of `static.rust-lang.org`, each checked against the sha256 that site publishes
beside it: `rust-1.100.1-x86_64-unknown-linux-musl.tar.gz` (installed to `/usr/local` with its `rustc`, `cargo`, `rustfmt`
and `clippy` components and the musl `rust-std`, so a session runs `cargo fmt` and `cargo clippy` itself) and
`rust-std-1.100.1-wasm32-unknown-unknown.tar.gz` (the only wasm target btm builds); `gcc` and `musl-dev` from Alpine are the
linker for host builds, and `scudo-malloc` is the `libscudo.so` that `wasm-ld` loads. There is no `rustup`. `build-image.sh` prints the versions of `rustc`, `cargo`, `cargo fmt`,
`cargo clippy`, `wasm-ld`, `wasm-tools` and `claude`, and fails unless `rustc` is 1.100.1.
`wasm-ld` is `lld` from Alpine edge's `lld22` apk, linked as `/usr/local/bin/wasm-ld`. Its libraries come from edge too:
`lld22-libs`, `llvm22-libs` and the `libxml2` 2.15 that `llvm22-libs` needs (`libxml2.so.16`). Their `usr/lib` is unpacked
into `/usr/lib` by `tar` rather than installed with `apk add`, because edge's `libxml2` package conflicts with the 3.22
`libxml2` that `libxkbcommon` and Mesa's `llvm20-libs` need; the dependencies they share with 3.22 (`libffi`, `libgcc`, `libstdc++`, `zlib`,
`zstd-libs`) come from 3.22 by `apk add`. Each edge apk is checked against its sha256, since edge drops old revisions.
btm's core embeds the Lua runtime module, which its `lua/build.sh` builds with clang 22.1.8, `llvm-ar`, `llvm-nm`,
`llvm-ranlib`, cmake, ninja and Binaryen 133's `wasm-opt` (ozgb/btm#286), so a session and `headbuild.py --core` need them
to build any core of btm `main`. clang comes from edge's `clang22`, `clang22-libs` and `clang22-headers` apks (22.1.8-r1)
and the three binutils from `llvm22` (22.1.8-r2), unpacked by `tar` in the same way (only `clang-22`, the `clang` link and
`/etc/clang22` of `clang22`, and only the three tools of `llvm22`) and linked into `/usr/local/bin`; their libraries are
`llvm22-libs` above and `clang22-libs`. cmake (3.31.7-r1) and `samurai` (1.2-r7, Alpine's `ninja`) come from 3.22 by `apk
add`, and `wasm-opt` is the static binary of Binaryen's `version_133` release tarball, checked against its sha256 and
installed to `/usr/local/bin`. `build-image.sh` also prints the versions of these and fails unless `clang` is 22.1.8 and
`wasm-opt` 133.
The windowed host's build and smoke check (#1678) need `alsa-lib-dev` with `pkgconf` (the library `cpal` links),
`xvfb` with `xvfb-run` and `xauth` (a virtual X server) and `xdotool` (to send it keys and mouse events), `mesa-vulkan-swrast` (the lavapipe Vulkan driver), `mesa-dri-gallium`
with `mesa-egl` and `mesa-gl` (llvmpipe for the GL path of `wgpu`), `vulkan-loader`, `vulkan-tools` (`vulkaninfo`, to see
which adapters a session has) and the X11, xkbcommon and Wayland client libraries that `winit` loads at run time.
The VM has no sound device and no GPU, so a session runs the host on `llvmpipe` or `lavapipe` and with no audio output.
The build is the only step with network, and it runs in a throwaway build machine whose network is
opened by `--net` on the command line, not by the Smolfile: smolvm bakes a machine's network setting
into the packed image, and `launch.py` switches it off again for every session. The result is
`cleanroom.smolmachine` (about 900 MB), packed from the build machine. The build also copies
`tools/cleanroom/managed-settings.json` to `/etc/claude-code/managed-settings.json`, the managed
settings file Claude Code reads on Linux. It denies the `WebSearch` and `WebFetch` tools, and the
agent (an unprivileged user) can't change it.

## Start a session

```sh
uv run tools/cleanroom/launch.py --tree DIR --datakit DIR --image FILE.smolmachine \
    [--session DIR] [--credential-file FILE] [--credential-kind oauth|api-key] [--nanolathe DIR] -- COMMAND [ARG ...]
```

`--tree` is the clean-room working tree (its own git repository), `--datakit` the data kit. A btm tree needs its
submodules checked out on the host before the session (`git submodule update --init` in the tree): the core build needs
`lua/vendor`, and the VM cannot fetch them, since the proxy allows only the hosts of `allowlist.txt` and the launcher refuses
GitHub there. When a session's branch moves a submodule's pin (or merges a `main` that does), run it again before the next
session. The
command runs in the VM as an unprivileged user with the host user's uid, in `/work`. A trial that
builds a wasm module, uses the mailbox and hands over a git bundle is `tools/cleanroom/trial.sh`:
`launch.py ... -- sh -c "$(cat tools/cleanroom/trial.sh)"`.

The launcher refuses (exit 2) before creating a VM when: a mount is, contains or lies inside this
repository or any of its worktrees (only `build/scratch` below a worktree is allowed, not that
directory itself), or overlaps `~/.claude*`, `~/.ta`, `~/.ssh`, `~/.config/gh`, `~/.config/bt-cleanroom`, `~/.gnupg` or
`~/source/repos`; the tree has no `.git` directory of its own or its git config names
byte-tactics; the tree and data kit overlap; either mount holds a file whose hash is in the canary
manifest; the allowlist is empty, lists an IP literal or lists GitHub, GitLab, Bitbucket, ghcr.io
or similar hosts; the credential file is missing, empty or readable by anyone but its owner, or holds a credential the host's
Claude Code uses (see Credentials); the image, smolvm or `/dev/kvm` is
missing; the session directory is, contains or lies inside this repository or `~/.claude*`
and the like, overlaps the tree or data kit, or holds a manifest file. The `smolvm machine create`
argv is checked against the same rules in code (no `--net`, `--ssh-agent` or other grants, exactly
the four mounts below, `/data` read-only, one socket mount), then the launcher
turns the machine's network off with `machine update --no-net` and refuses to go on if smolvm still
reports one.

## Nanolathe files for a port session

```sh
uv run tools/cleanroom/launch.py --tree DIR --datakit DIR --image FILE.smolmachine --nanolathe CHECKOUT -- COMMAND [ARG ...]
```

For a port session of #1700 only (the data-loading port, ozgb/btm#29 and #34). The human's decision of 2026-11-24 on
ozgb/btm#29 lets its implementers read some files of [nanolathe-gg/nanolathe](https://github.com/nanolathe-gg/nanolathe)
at commit `9e8daaf1bc9429d55157a7f5abf2a1e35ecd5e46` and nothing else of it. `--nanolathe` takes a git checkout at that
commit (`NANOLATHE_PIN` in `launch.py`) and makes these paths visible at `/data/third_party/nanolathe/`, read-only, with
their relative paths kept: `vfs/`, `formats/*.go` (not `formats/zrb/`), `internal/cob/load.go` and `load_test.go`,
`research/formats/` `README`, `hpi`, `tdf`, `fbi`, `cob`, `gaf`, `3do`, `tnt`, `ota`, `pcx`, `pal`, `fnt`, `gui` and `wav`
(each a `.md`), `LICENSE`, `NOTICE.md` and `docs/PUBLICATION.md`. The rest of `internal/cob/` (the script VM), every other
package, `research/retail-executable-spec/` and `internal/sim/numeric` are never present, and neither is anything else of
the checkout.

A session started without the option has no `third_party` and the mounts of "What the VM sees".

How the files get there: smolvm mounts a directory at one guest path, and a second share can't be nested in a read-only
share without a mount point in it, which the kit does not have and the launcher does not write. So the launcher builds
`SESSION/data` (inside the session directory, hard links of the kit's files, copies when a link is not possible, and the
allowed Nanolathe files as copies) and mounts that at `/data` instead of the kit. The kit is not changed, `check_argv`
still allows exactly the same four mounts and the socket, and `/data` must still be read-only. Each file is read once with
no symlink followed and written from the bytes read, after its git blob hash equals the one at the pinned commit, so the
session sees the pinned content whatever the checkout holds outside the list. Git runs with `--no-replace-objects`, and a path with an empty, `.`, `..` or `.git` component, or one that is not UTF-8, is refused. The new directories are mode 0o555 and the files 0o444. The canary scans the new files with the rest
of the VM (they are third-party, so they are not in the manifest), the manifest scan also runs on `SESSION/data` on the
host, and the allowlist does not change.

The launcher refuses (exit 2, before any VM) when: the option comes with `--review`; the checkout is not a git checkout of
its own at the pinned commit; an allowed path is missing, is a symlink (or a path through one), is not a regular file at
the pinned commit, or differs from its blob at that commit; the kit already has a `third_party`; or the checkout overlaps
the tree, the kit, the session directory, this repository or any other place a mount may not touch (the rules `check_mount`
applies). A checkout that is not a git repository is refused: the hash check needs the commit.

## What the VM sees and what crosses

| In the VM | Host side | Direction |
| --- | --- | --- |
| `/work` | the clean-room tree | read-write (read-only with `--review`) |
| `/data` | the data kit | read-only |
| `/srv/outbox` | `SESSION/outbox` | read-write: gate requests, the git bundle and a review report |
| `/srv/inbox` | `SESSION/inbox` | read-only: gate results, written by the broker only, and a handed-in review report |
| `/srv/proxy.sock` | a Unix socket served by `proxy.py` | the only way out |

The VM has no network device that reaches anything. `launch.py` starts `socat` in the VM so that
`127.0.0.1:3128` forwards to `/srv/proxy.sock`, and sets `HTTPS_PROXY` to it. The home directory
(`/home/agent`) is fresh in every VM, with no Claude Code memory or credentials, and a git config
with an identity and no remote. The credential is passed to the agent
command by `--secret-env` and never written to disk (see Credentials).

- **Web tools:** server-side web search and fetch run on Anthropic's side, so the allowlisted
  API host would give the agent the web. The managed settings deny the two tools and the canary
  checks the file. With a subscription token there is no organisation setting to switch the
  server-side tools off, so these managed settings are the only control (see Credentials).
- **Network:** `proxy.py` accepts only `CONNECT host:port` for the exact pairs in
  `tools/cleanroom/allowlist.txt` (the Anthropic API and the crates.io index and download hosts),
  resolves them on the host, refuses names that resolve to loopback or private addresses, and logs
  every request as a JSON line in `SESSION/proxy.log`. A tunnel to a host name must open with a
  TLS ClientHello whose server name is that host, else the proxy closes it and logs
  `sni_refused`. After the session `launch.py` runs
  `proxy.py --check-log`, which fails if any logged request is off the allowlist. The canary
  probes go to `SESSION/canary-proxy.log` (the log is rotated by SIGHUP once the canary passes).
- **Code review:** `launch.py --review` starts a review session (#1218): `/work` is mounted read-only and the broker
  runs with `--review`: it pushes nothing, answers every gate request with an error, and takes the report. The
  reviewer writes `/srv/outbox/.review.tmp` and renames it to `review.md`; the broker opens it as it opens a bundle
  (`O_NOFOLLOW`, a regular file of at most 1 MiB, UTF-8) and copies it to `SESSION/review.md`, with its sha256 in
  `SESSION/review.state`, once per distinct report. No other broker takes a report. `launch.py --review-report
  R/review.md` copies that report, unchanged, into the next session's inbox as `/srv/inbox/review.md`, and refuses
  a file not named `review.md`, a symlink (R included), or one whose sha256 is not `R/review.state`. Both files are
  plain files on the host, so this catches a mistaken edit, not a forgery.
- **Proxy log check:** after every session `launch.py` runs `proxy.py --check-log` and writes its output to
  `SESSION/check-log.txt`, ending `check-log: pass` or `check-log: fail (exit N)`. A failure makes the exit status
  5 when the agent's was 0. A failure that lists only refused requests (every request line `"status": 403`, or 400, and no `tunnels refused for a server name that is not the target` line) doesn't block a merge: the spec writer lists each refusal in the hand-over (the `spec-writer` and `maintainer` skills).
- **Git:** the agent runs `git bundle create /srv/outbox/.btm.tmp BRANCH ...` and renames the
  file to `/srv/outbox/btm.bundle`. No repository is shared: the broker opens the bundle with
  `O_NOFOLLOW` through a descriptor of the outbox directory (a symlink is refused), checks that it
  is a regular file of at most 1 GiB, copies its bytes into a file the VM can't write, runs
  `git bundle verify` against `SESSION/bare/btm.git` (a bundle whose prerequisite commits the bare
  repository lacks fails) and fetches `refs/heads/*` from the copy without force, with hooks,
  system and global git config off and `transfer.fsckObjects` on. A bundle is a pack and refs
  only, so it carries no alternates, hooks or config, and the guest can't make the broker read any
  path on the host. Each distinct bundle is processed once. The bare repository accepts only
  `refs/heads/impl/<name>`, where `<name>` is one or more `/`-separated segments matching
  `[a-z0-9][a-z0-9._-]*` (no `..`, no segment ending in `.` or `.lock`): `main`, a name starting with `-`, tags
  and everything else are refused and logged. The broker then pushes each such branch whose commit changed to
  `ozgb/btm` and opens a pull request into its `main`, with the token from `~/.config/bt-cleanroom/btm-token`
  (`--btm-token-file`), read when it pushes and given to git through `GIT_ASKPASS` for that one process
  (`tools/cleanroom/askpass.sh` prints it from an environment variable) and to the API in one request header. It is
  never in the broker's environment, a git config file or a log line. A token file that is missing, empty or readable
  by group or others means nothing is pushed. A branch is pushed again only when its commit changes, a failed push or
  pull request is retried on the next pass, and `--no-push` turns pushing off.
  The body of the pull request comes from the branch: when the pushed commit holds a regular file `NONCONFORMANT.md`, in
  the module's directory (`core/` for every `impl/engine-*` branch, `<name>/` for any other `impl/<name>`) or
  else at the repository root, the broker reads it from the bare repository and puts its text, unchanged, under the heading
  `## Decisions that may not conform (from NONCONFORMANT.md at <sha>)` after `Opened by the clean-room broker.`. Each later
  push of the branch replaces the body of its open pull request in the same way (the lookup and update use the pull-request
  scope the token already has), whether the broker opened the pull request or GitHub answered that one exists. The implementer
  prompts ask for that file: it lists each decision the implementer made that may not conform to the spec or the kit, which
  is what ozgb/btm's `AGENTS.md` asks of a pull request description. A file that is not UTF-8 text, holds a NUL, is not a
  regular file or is over 1 MiB is refused and logged once (the body is left as it was), a text too long for a pull request
  body is cut at GitHub's limit of 65536 characters, and with no file the body stays `Opened by the clean-room broker.` and is
  never updated.
  A branch kept after its pull request merged or closed gets a new pull request: when a push finds no open pull request for
  the branch (the lookup that updates the body, with or without the file), the broker forgets the earlier one and opens another
  in the same pass, with the body from the file. A branch with no commits that `main` lacks gets none (GitHub refuses it with "No commits between"; the broker records the pushed commit, logs it once and
  asks again only after the branch has a new commit).
  Before each push the broker checks every blob in the branch's history and refuses the push (logging the path, never content,
  once: the refused commit is recorded in `push.state` and not retried, and `SESSION/inbox/push.json` lists each refusal's
  commit, path and reason, so the agent learns why; a new commit on the branch is checked afresh) when a path ends in `.wasm`, a blob's sha256 is in the
  session's `manifest.txt` or equals a `*.wasm` under `build/modern` or `build/wasm-modules`, or the session has no manifest.
- **Gate:** the agent creates `/srv/outbox/ID/module.wasm` and `/srv/outbox/ID/subsystem`, then
  `/srv/outbox/ID/ready`. The broker opens the request directory and each file with `O_NOFOLLOW`
  relative to a directory descriptor, checks the opened descriptors (regular files only), reads
  the module once, checks id, subsystem name, size and wasm magic, and runs the real gate on the host:
  `tools/oraclegate.py SESSION/gate/ID/module.wasm --subsystem NAME --out SESSION/gate/ID/out` (#731), in its own
  directory outside the mailbox, with a timeout (`--gate-timeout`, default four hours). It copies only
  `out/result.json` to `SESSION/inbox/ID.json`: the reports in `out/logs/` and the runtime stay on the host, and a
  run that writes no usable result (or one over 1 MiB, or not a JSON object) answers with an `error` and no log text.
  A result that is an error of the host (`docs/module-abi.md` section 15, "An error of the host": the replayer is missing or
  wine can't start it) answers with an `error` and a `reason` (`host-runtime` or `host-replayer`) and no other text, and the
  gate's timeout with an `error` and `reason: host-timeout`; a recording that failed to run has its own `reason` in the
  result, which says whether the fault is the host's or the module's.
  The result is the one of `docs/module-abi.md` section 15: `verdict` `equal` when every scenario and recording is
  equal. A `refused` result crosses with check-module's problems, or with the refusal's `reason` and `class` and the
  broker's own fixed sentence for them, never the loader's text (section 15, "What a refusal says"); any other form of
  `refused` crosses as `reason: unknown`.
  A core request is `/srv/outbox/ID/core` (an x86_64 Linux executable), `/srv/outbox/ID/module.wasm` (its
  wind_meteors module) and `ready`. The broker opens the files the same way and checks that the core has the ELF magic and
  is at most 256 MiB, and that the module has the wasm magic. A request with both `core` and `subsystem` is refused. It
  runs `tools/coregate.py CORE --module MODULE --sandbox IMAGE --out DIR` in `SESSION/gate/ID/` on the host, where `IMAGE`
  is the broker's `--core-image` (`serve` and `once`; `launch.py` passes the session's image). The core runs only inside a microVM of that image that
  `tools/cleanroom/coresandbox.py` starts: no network, one host directory mounted read-write at the same path, and the
  same share rules as a session mount. With the broker's `--game-dir` the core gate also mounts that game directory
  (`~/.ta`) read-only at `/game`, in that machine alone and for the gate run alone (the raster group,
  `docs/core-gate.md`); it is never one of the agent session's mounts, and it is the only retail data the gate gives a core.
  The sandbox checks it apart (an existing directory, no colon, not the repository, the share or a forbidden home path, but
  `~/.ta` itself may be it). Without `--game-dir` the group is `not_judged`. Only `out/result.json` crosses, as `inbox/ID.json` with `"gate": "coregate"`.
  Without `--core-image` a core request is answered with an `error` saying the core gate is not configured.
  A core or module request may also have a file `/srv/outbox/ID/fast` holding the text `fast`: the broker then runs the gate with `--fast`
  (the fast set, below), and the answer says `"fast": true`, also a refusal's. Without the file the request is judged on the full set; any
  other text is refused, and so is a presentation request with the file (the presentation gate has no fast set).
  A presentation request is `/srv/outbox/ID/module.wasm`, `/srv/outbox/ID/presentation` (the text `tier` or `all`, empty meaning
  `tier`) and `ready`, opened and checked the same way; with `core` or `subsystem` as well it is refused. The broker runs
  `tools/presentationgate.py --check --module MODULE --out DIR [--tier]` (with `--game-dir` when the broker has one) in `SESSION/gate/ID/`
  and lets only `out/result.json` cross, as `inbox/ID.json` with `"gate": "presentationgate"`, cut to the verdict, each scope's `equal` or
  first difference, for a differing scope each differing scenario's first difference (scenario, frame, tick, scope, item:
  never a stored value) and, for a refused module, the one line of the refusal (`docs/presentation-gate.md`,
  "Submitting a module"). A request in which no scenario ran to its end (each
  one failed, a saver's failure included) and the module refused none answers with an `error` and `reason: no-run`. A review
  broker answers it with an error. The gate gives the host the module as `submitted.wasm` (a request's file is always `module.wasm`, but a direct
  `presentationgate.py --check --module` run may name it like a runtime module), and the
  host loads it with a table of its own: it shares the game's memory but reaches no other module's table entry
  (`docs/presentation-interface.md`, section 4).

## The head's own build

The gate judges the module the agent submits, not a module built from the branch the broker pushes. The two are the same
bytes when the host builds the pushed head with the toolchain the image installs (`Smolfile`: Rust 1.100.1, `wasm-ld`
22.1.8, wasm-tools 1.262.0), so the gate goes on judging the submitted module, and the hand-over checks that the head
builds it. A module names the rustc that built it in its `producers` section, and another rustc also changes its code,
data and name sections. The host builds of ozgb/btm#306 that differed by 13 bytes from the session's gate modules (#1926)
were made by Fedora's rustc 1.99.1: `/usr/bin/cargo` ignores `RUSTUP_TOOLCHAIN`, and it comes first whenever
`PATH=/usr/bin:$PATH` is set for `wine` (Host setup) or for the `wasm_runtime` build. Built with rustc 1.100.1, the two heads
give the gate modules byte for byte (`6d0dc690` at `c9b664e`, `b9743606` at `f21fe6d`).

```sh
uv run tools/cleanroom/headbuild.py --repo TREE --commit SHA --crate DIR --out DIR [--session S | --module FILE]
uv run tools/cleanroom/headbuild.py --repo TREE --commit SHA --core --out DIR [--image FILE --datakit DIR] [--session S | --core-file FILE]
```

`headbuild.py` exports the committed tree of `SHA` (`git archive`, so uncommitted files take no part) into `OUT/tree` and
runs `sh build.sh` in the crate directory with `RUSTUP_TOOLCHAIN` set to the `Smolfile`'s Rust version. It refuses (exit 2)
before the build when `rustc`, `cargo`, `wasm-ld` or `wasm-tools`, as the build finds them on `PATH`, reports another
version than the `Smolfile`'s, and after it when the module's `producers` section names another rustc. It prints build.sh's
exit status and last line (exit 3 when build.sh fails) and the module's sha256 and size. With `--session S` it compares
the module with each request's `S/gate/ID/module.wasm`, the bytes the gate judged, prints each request with the same bytes
and its verdict, and ends `headbuild: same module, judged VERDICT in ID` with the last such request (exit 0). A head whose
module matches no request exits 1 and prints the sections that differ and both `producers` sections. The host needs
rustup with that Rust version and its `wasm32-unknown-unknown` target, `wasm-ld` 22.1.8 and wasm-tools 1.262.0 for this
check; the sessions themselves need none of them.

A verdict carries over to a pushed head only when `headbuild.py` on that head ends `same module` (or `same core`): then the
head builds the judged module or core, and no second gate run of a host build is needed. The broker does not build the head
itself: the build runs the agent's build scripts, and the broker would need the host toolchain the check needs, for every
request.

A core is checked the same way, but not with the host's toolchain: `--core` builds it in the session image's own
userland, so the core the host builds is the core the session built, byte for byte. A core is built with `cargo build --release --target x86_64-unknown-linux-musl`, the form btm's
`core/.cargo/config.toml` names for its gate (a static, non-PIE executable), in a session as on any host: that file gives
its static flags to that target only, and without `--target` cargo passes a target's flags to the procedural macros too,
which wasmtime's cannot be built with (#1951: since `jit` became btm's default feature, a plain `cargo build --release`
in the image fails with `cannot produce proc-macro for async-trait`). A host toolchain can't build the same bytes even with that `--target`:
cargo hashes the whole of `rustc -vV` into every crate's `-C metadata`, the `host:` line with it, so a glibc-hosted rustc 1.100.1 gives other crate
metadata than the VM's musl-hosted one. The metadata feeds the symbol names, the type ids and the code (#1926: the core
of ozgb/btm#316 at `517ad70` came out 4632 bytes longer on the host with its paths remapped; #1928: a two-line crate
gives another `-C metadata` and other bytes when only the `host:` line of `rustc -vV` changes). Changing what the VM
passes would not help, and the linker would still be Fedora's `gcc` and binutils instead of Alpine's.

`headbuild.py --core` unpacks the root layer of the `.smolmachine` the session ran in (once per image, into
`~/.cache/bt-headbuild/SHA256/root`, about 2.2 GB) and runs the build in a bubblewrap container whose root is that layer,
read-only: the image's rustc, cargo, `gcc`, binutils and musl, with the committed tree at `/work`, a fresh cargo home at
`/home/agent/.cargo` and the session's data kit read-only at `/data` (the module crates' `build.sh` read `/data/tools/`),
the paths the session's build embeds. The container sees no host file outside those. `git archive` leaves git submodules
out, so before the container starts `headbuild.py` writes each submodule the head pins (btm's `lua/vendor/lua` and
`lua/vendor/wasi-libc`, not recursively, as btm's workflows check them out: the build needs no submodule of a submodule) into the tree at the pinned commit: from
`TREE`'s own submodule objects when they hold that commit (a clone where `git submodule update --init` ran), else fetched on
the host, that commit only, over https from the url in the head's `.gitmodules`. It refuses (exit 2) a submodule it can
get neither way. The container first fetches the crates with
the host's network (`cargo fetch` in each directory of the tree with a `Cargo.toml` outside the submodules, which runs none
of the tree's code; wasi-libc's `tools/wasi-headers` crate needs a nested submodule and the build does not use it),
then builds with no network at all: `sh build_modules.sh` (when the crate has one) and `cargo build --release --target
x86_64-unknown-linux-musl` in `core/`, the procedure the core prompt asks for. The core is
`core/target/x86_64-unknown-linux-musl/release/core`, and with `--session S` it is compared with
every core request's `S/gate/ID/core`: the run ends `headbuild: same core, judged VERDICT in ID`, with `(fast)` after a
verdict on the fast set. `launch.py` writes the image's path and sha256 and the `/data` directory to `S/launch.json`, so
`--image` and `--datakit` default to the session's, and an `--image` of another sha256 is refused. Without `--session`
or `--core-file` it only builds, which is how a control on the parent is built. The host needs `bwrap` and Python 3.14
(`uv run`) for the image's zstd; no Rust toolchain of its own.

Checked on #1928: two VM sessions built ozgb/btm `03918ce` (`impl/engine-play`) into the core `386a949a…`, 12870504
bytes, and `headbuild.py --core` on the host built the same bytes from the committed tree with the image of those
sessions.
Checked on #1946 with the image that first held the Lua module's toolchain: a VM session built ozgb/btm `main` at
`bb89bd9`, its submodules checked out on the host, into the core `c831e46e…`, 12267600 bytes, and `headbuild.py --core`
built the same bytes from the committed tree, its submodules fetched.
Checked on #1951 with that image, after btm made `jit` its default feature: `headbuild.py --core` built ozgb/btm `main` at
`05b4087` twice into the core `f4ec7239…`, 27429656 bytes, and the head of ozgb/btm#355 (`80ee092`) twice into
`1ea10c63…`, 28500560 bytes, each a static, non-PIE executable.

## The process that runs a module

A submitted sim or presentation module is loaded by the game (or by the replayer) on the host, in one process that shares
its linear memory with the compiled engine, so the process, not the module, is what is contained. The module gate (scenarios,
the recordings the replay gate plays, and the replayer route of a blocked entry) and the presentation gate with `--module`
run the game and the replayer only in a bubblewrap container, set up for each game or replayer run. The core gate is separate:
a submitted core runs in the microVM above, and the module it is given is only a file there.

The contained process sees:

- the host's system directories (`/usr`, and the `/etc` files of the loader, users, name service, time zone and Wine's
  alternatives), read-only, and so everything installed there; and a `/tmp`, `/proc` and `/dev` of its own;
- one writable directory: a copy, in memory, of the run's own directory with the game directory and the Wine prefix. On
  the scenario route the runtime, the module and the scenario are in that directory; on the replayer route it holds the
  prefix alone, taken straight from the host's template prefix, with no copy of it made on the host's disk first. Small
  files are copies, so the process can change them (a change reaches no other run, and no host file); the larger files and
  the Wine system tree are links to the host's files, which are mounted read-only. The game data is linked the same way;
- read-only, at their own paths, on the replayer route: the runtime directory (the replayer, the loader library, the
  manifest and the module) and the recording; the game directory on both routes;
- an empty environment but the Wine variables of the run, no capabilities, no further user namespace, and no network: its
  only interface is a loopback of its own. Its standard input is empty.

It does not see the repository, any clone or worktree, the home directory, the host's credentials or environment, the
reference data the verdict is compared with, or another run's files. The comparison with the stored data happens outside,
on files copied back from the run: every read of what the process wrote (the copying back, the live trace the gate follows,
the files it keeps and the end-of-run copy) opens every component of the path without following a link, takes regular
files only and stops at a size cap (a small one for the crash note), then applies the same filters as before. No log of
the contained process crosses to the session; only the fixed-form result does.

### What a run can use

| Limit | Per game or replayer run |
| --- | --- |
| Bytes it can hold in its work directory, `/tmp` and `/dev/shm` together | 3 GiB |
| Files and directories there | 100,000 |
| Processes and threads | 1,024 |
| Bytes of standard output and standard error | 64 MiB |
| Bytes copied back from the run to the host's disk | 3 GiB |

Every other path is read-only, so the first two rows are all it can write: they are one size-limited tmpfs (memory and
swap, not disk) that goes with the run. Standard output and error reach the host through a pipe. Of what the run wrote,
only the files the gate reads are copied back. The limits leave room above the run with the largest
stored output, the longest scenario of the full suite with its recording: it holds 1.6 GB in the tmpfs, in about 2,500
files, copies 1.5 GB back (a little over 1 GiB of it the recording), writes 22 KB of output and runs about 60 processes
and threads on a host with 20 processors.

A second, trusted bubblewrap container holds the tmpfs and watches the run; the module's process runs in a container
inside it and can neither see the watcher nor change a limit. The limits are enforced in two ways:

- bytes (the size of the tmpfs), files and directories (its number of inodes) and processes and threads (a limit counted
  in the run's user namespace): the kernel refuses what would go over, and the watcher, looking several times a second,
  ends a run that is at one of them;
- output and the bytes copied back: the kernel limits neither. The watcher passes the output on up to its limit, drops
  what is over it and ends the run, and it counts what it copies back.

A run that reaches a limit is killed, nothing is copied back from it, and it is reported as a failed run, never as equal
and never tried again: on the replayer route and in the module gate's first, short run of the game as
`reason: host-runtime`, elsewhere as the failure of the run. A run that leaves no report of its limits (the watcher was
cut off) fails the same way. A run that reaches the limit on bytes, files or processes and gives it back between two looks
is held to it but not reported; whatever the kernel refused it is still missing from its results. When the gate itself
runs as root, the kernel does not apply the limit on processes and threads (user ID 0 is exempt from it), so only the
watcher's looking holds it.

`tools/coregate.py --fast` and `tools/oraclegate.py --fast` (recordings route) judge a shorter set, for an implementer's gate requests and interim checks (`tools/fastset.py`: the play scenarios of at most 3000 ticks; the recordings whose stored seconds in `tests/replay/recording_seconds.json` are at most 30, or unknown). The result says `"fast": true`, and the summary and the last line say fast. With `--scenario NAME` the core gate plays the named scenarios whatever their length and the result is not fast. A hand-over, a merge into btm and every verdict a maintainer acts on are judged on the full set, the default.

The limits are per run, and the tmpfs is the host's memory. The scenarios of the scenario route are played at most one
game per run slot of the machine at a time (half its processors and at most 10 slots, unless the host sets another
number), so with 10 slots those games can hold 30 GiB (10 x 3 GiB) of memory and swap between them. Other runs take no
slot, and each gate running adds them to that: a module gate its first run (one, up to 3 GiB), then the games that
record its replayed scenarios, two at once (up to 6 GiB), or on the recordings route its replayer runs, `--jobs` at once (the default is the number of run slots, at most 4, up to 3 GiB each, so up to 12 GiB);
and a presentation gate two runs at once unless told otherwise (up to 6 GiB). What a run copies back is memory too when
the run's directory is itself on a tmpfs, up to 3 GiB a run until it is deleted.

When the containers cannot be set up (no `bwrap`, user namespaces refused, or any other start failure) the gate runs nothing
and answers with an error and `reason: host-runtime`. So a host that refuses the container runs no module and answers
`host-runtime`: it needs unprivileged user namespaces that may mount a tmpfs, and having `bwrap` is not enough (GitHub's
`ubuntu-26.04` runner refused that mount with "operation not permitted" in December 2026).

What containment does not cover: the process still holds the compiled engine and the game data it needs, so a module can read
them (the engine is the reference's, not the stored values; the retail data is the host's own copy). The module can still
use the shared memory and the function tables as before: that is the interface, not a leak. A run may spend its time budget
and use the host's CPU and memory: the process's own memory has no limit, and what the gate keeps of failed runs stays on
the host's disk. The kernel is shared: a flaw in it, or in bubblewrap or Wine, is not contained (the microVM of the core
gate is the stronger boundary, and not used here because the game runs only under Wine).

## Credentials

Two secrets live on the host, in `~/.config/bt-cleanroom/` (mode 700, files mode 600). They are files, not environment
variables: a variable in a shell profile would reach every Claude Code session on the host. A tool reads a file
when it needs the secret and hands it only to the process that uses it.

| File | Holds | Read by |
| --- | --- | --- |
| `anthropic-impl-key` | the implementer's `CLAUDE_CODE_OAUTH_TOKEN` (`claude setup-token`) | `launch.py`, for the agent command |
| `btm-token` | a fine-grained GitHub token for `ozgb/btm` only | `broker.py`, when it pushes |
| `gate-token` | (later, #797) the gate agent's own btm token | the gate agent's tooling |

**The btm token:** repository access to `ozgb/btm` and nothing else. Contents read and write (push the session's
branches), Pull requests read and write (open the pull requests), Metadata read, everything else "No access". Workflows
stays off, so GitHub refuses any push that changes `.github/workflows/` and a session can't change the CI that builds the
artifact the gate runs. Administration stays off. The token has an expiry date. #797's gate token is a second token
(Actions read, Pull requests read and write, Contents read), so that a leak of one exposes only its own permissions.

**The session credential:** `launch.py --credential-file FILE` (default `~/.config/bt-cleanroom/anthropic-impl-key`)
`--credential-kind oauth|api-key` (default `oauth`). It reads the file itself and gives the value to the agent command with
`--secret-env` as `CLAUDE_CODE_OAUTH_TOKEN` (`oauth`) or `ANTHROPIC_API_KEY` (`api-key`). It refuses to start (exit 2) when
the file is missing, empty, not owned by you or readable by anyone but its owner, or when the value equals a credential the
host's Claude Code uses: `ANTHROPIC_API_KEY` or `CLAUDE_CODE_OAUTH_TOKEN` in the launcher's environment, or the access
token in `~/.claude/.credentials.json`. The refusal never prints the value.
When `CLAUDE_CONFIG_DIR` is set in the launcher's environment, the same holds for the token in `$CLAUDE_CONFIG_DIR/.credentials.json`, and a mount or session directory that is, contains or lies inside that directory is refused too (the canary checks that it is absent in the VM).

**Never set `ANTHROPIC_API_KEY` or `CLAUDE_CODE_OAUTH_TOKEN` on the host**, in a profile or a shell: Claude Code reads
either one in preference to its normal login, so every host session would use that credential, and the launcher refuses a
file that holds the same value.

**What a subscription token changes:**

- Web search: a subscription has no organisation setting that switches off server-side web search and fetch. The managed
  settings that deny `WebSearch` and `WebFetch`, checked by the canary, are the only control. Claude Code doesn't offer a
  denied tool to the model, so that holds, but it is one layer where an API key's organisation would have given two.
- Usage: implementer sessions draw on the same limits as the human's own sessions.
- Hosts: the allowlist (`api.anthropic.com` and the crates.io hosts) should be enough for OAuth. The first session's
  `proxy.log` shows whether Claude Code needs another host.

**Host deny rules:** to keep a host agent from reading the secrets by accident, add this to `$CLAUDE_CONFIG_DIR/settings.json` (default `~/.claude/settings.json`)
(a guard against accidents, not a boundary: every agent runs as the same user, and a separate Unix user for the broker
would be the real one):

```json
{
  "permissions": {
    "deny": [
      "Read(~/.config/bt-cleanroom/**)",
      "Edit(~/.config/bt-cleanroom/**)",
      "Bash(cat ~/.config/bt-cleanroom:*)",
      "Bash(cat ~/.config/bt-cleanroom/*:*)",
      "Bash(head ~/.config/bt-cleanroom/*:*)",
      "Bash(tail ~/.config/bt-cleanroom/*:*)",
      "Bash(less ~/.config/bt-cleanroom/*:*)",
      "Bash(grep * ~/.config/bt-cleanroom/*:*)",
      "Bash(ls ~/.config/bt-cleanroom:*)",
      "Bash(cp ~/.config/bt-cleanroom/*:*)",
      "Bash(base64 ~/.config/bt-cleanroom/*:*)"
    ]
  }
}
```

A rule that matches a command's text can't see a path built in a script, so it stops accidents only. The launcher also
never mounts `~/.config/bt-cleanroom` (or a directory that contains or lies inside it), and the canary checks that
the path doesn't exist in the VM, in the same way as `~/.config/gh`.

## First real session

Run these on the host, from a worktree of this repository, with `build/modern` built and the `replay_native_test` and `wasm_runtime` targets built
(`cmake --build build/modern --target replay_native_test wasm_runtime`; the real gate needs both, and `launch.py` refuses to start
without them), and `~/.ta` as `--game-dir`. Do not set `ANTHROPIC_API_KEY` or `CLAUDE_CODE_OAUTH_TOKEN` in the shell.

```sh
export UV_PYTHON=/usr/bin/python3.14 WINEARCH=win64 WINEDEBUG=-all WINEPREFIX=$PWD/build/scratch/cleanroom-wine
unset DISPLAY WAYLAND_DISPLAY
D=build/scratch/cleanroom-first
# 1. the image (once)
tools/cleanroom/build-image.sh build/scratch/cleanroom-image
# 2. the data kit and a working tree that is its own git repository
uv run tools/oraclekit.py export $D/datakit
git clone https://github.com/ozgb/btm.git $D/tree
# 3. start the session: the VM, the proxy, the broker (real gate, pushes to ozgb/btm) and the agent command
uv run tools/cleanroom/launch.py --tree $D/tree --datakit $D/datakit --session $D/session \
    --image build/scratch/cleanroom-image/cleanroom.smolmachine --game-dir ~/.ta -- COMMAND
```

Run the broker, and so the gate, in its own `WINEPREFIX` (as above): the recordings route runs `wine` in the broker's
environment, and a broken default `~/.wine` (`wine: could not load kernel32.dll`) failed every recording of #1191's run. With
the host check of `oraclegate.py` such a prefix is now an `error` with `reason: host-runtime`, not a `failed` verdict.

The real gate needs `--game-dir` when the game is not in a Steam or GOG default place; without it the gate fails with
"no Total Annihilation install found". `launch.py` forwards it to `broker.py --game-dir`.

1. Builds the image: Rust, wasm-tools, wasm-ld and Claude Code, with network, once.
2. `oraclekit.py export` writes the data kit the agent reads at `/data`; the clone is the agent's `/work`. On a commit
   without an `interfaces-v*` and `reference-traces-v*` tag it refuses; `--untagged` writes a kit without a version.
3. `launch.py` runs the canary checks (it stops before the agent on any failure), then COMMAND as the unprivileged
   user with the implementer credential. COMMAND is the implementer's Claude Code invocation, for example
   `claude -p "Implement wind_meteors from /data; submit it through /srv/outbox"`.

In the VM, the agent submits the 3.1c wind/meteors module through the mailbox. The module is `build/modern/wind_meteors.wasm`
(the build's own copy of `build/wasm-modules/wind_meteors.wasm`, #9); to test the path without an agent, run COMMAND as
`sleep 900` and, in a second shell, copy it into `$D/session/outbox/` as the agent would:

```sh
R=$D/session/outbox/req1; mkdir $R
cp build/modern/wind_meteors.wasm $R/module.wasm
echo wind_meteors > $R/subsystem
touch $R/ready
```

4. The broker runs `oraclegate.py` on it; read the answer when it appears (the module is the shipped one, so the verdict is
   `equal` for every scenario and recording):

```sh
cat $D/session/inbox/req1.json
```

5. The pushed branch and its pull request: the agent commits on a branch `impl/<name>` in `/work`, writes a bundle
   (`git bundle create /srv/outbox/.btm.tmp impl/<name>`, renamed to `/srv/outbox/btm.bundle`), and the broker pushes it and
   opens the pull request on `ozgb/btm`, with the body from the branch's `NONCONFORMANT.md` when it has one.
   `cat $D/session/broker.log` shows `push:` and `pull request:` lines.
6. After the session, `launch.py` has already run the proxy log check; run it again and read the log:
   `uv run tools/cleanroom/proxy.py --check-log $D/session/proxy.log --allow tools/cleanroom/allowlist.txt` prints
   `all on the allowlist` and exits 0 when no request left the allowlist (and fails on a refused server name).

## Canary checks

`canary.py` runs in the VM as root, before the agent starts, with `manifest.py` copied beside it
and the manifest built on the host from this repository's `src/`, `include/`, `orig/TotalA.exe`
and `~/.ta/TotalA.exe`. A failing check stops the session with exit 3, and so does a canary directory that is still in
the VM after `launch.py` deleted it (the agent never sees the manifest). The checks: the host's
paths (home, `~/.claude`, `~/.ta`, `~/.ssh`, `~/.config/bt-cleanroom`, `~/work`, each worktree) do not exist; no default
route; `github.com` does not resolve and direct TCP to public addresses fails; the proxy answers
403 to `github.com`, `api.github.com`, `raw.githubusercontent.com`, port 22, loopback and the
metadata address; no GitHub or SSH variables in the environment and no `.ssh`, `gh`, `bt-cleanroom`, `.claude` or
credential files in the home directory; `/etc/claude-code/managed-settings.json` denying
`WebSearch` and `WebFetch`; a planted copy under another name is found by the scanner
(so a broken scanner can't pass); and no file anywhere in the VM, mounts included, hashes to a
file of the manifest (files over 64 MiB are skipped and counted).

## Limits

- The proxy checks the server name of the first TLS record and then tunnels the rest without
  looking inside it, so an agent can send anything to the Anthropic API or crates.io (publishing a crate would need a token the VM
  doesn't have). The allowlist is the control; keep it short.
- Rust's registry hosts are allowed, so a crate that embeds decompiled code could be fetched if one
  existed; the data kit and spec rules (#180) cover what the agent is told, not this tooling.
- The hash scan finds copies, not rewrites or recollections. It is a backstop to never mounting
  the repository.
- The outbox is written by the VM and read by the host. The broker reads it as data (opened
  with `O_NOFOLLOW`, regular files only, size-capped, names validated; the bundle goes through
  `git bundle verify` and `fsckObjects` with hooks and config off), but a git or filesystem bug
  on the host would be reachable from the VM.
- smolvm runs the VM as the host user; virtiofs shares expose that user's ownership, which is why
  the agent runs with the host uid. smolvm's state directory holds the machine
  until `launch.py` deletes it (`--keep` leaves it).
- The VM's CPU, memory and the 20 GiB disk are smolvm's defaults (4 vCPUs, 4 GiB here); nothing
  limits time except the command's own.
- Starting a VM needs KVM, so the CI tests (`tools/test_cleanroom.py`) cover the refusal rules,
  the manifest, the proxy, the canary functions and the broker, not a VM boot.
