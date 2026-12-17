# Instructions for coding agents

This is the moddable fork of TA: Byte Tactics. Byte Tactics is a matching
decompilation of Total Annihilation 3.1c: source that compiles, with the
original Visual C++ 5.0, to the shipped exe byte for byte. This fork makes that
source deterministic, traces it and cuts it into subsystems behind seams, so
that it can serve as the oracle and the contract for a clean-room
re-implementation in Rust ([ozgb/btm](https://github.com/ozgb/btm)).

The work runs in three milestones:

1. **This repository** (#2): the reference, its traces and the tools that
   judge a re-implementation by its behaviour alone.
2. **The clean-room engine** (#180, in ozgb/btm): Rust, MIT, with each
   subsystem a WASM module over one shared memory, written from
   behaviour-only specs by agents in a sandbox that can't reach this
   repository.
3. **The features on that engine** (ozgb/btm#1): multiplayer, native and
   browser hosts, and mod support.

The one rule above all others is **conformity**: the game logic behaves
exactly like 3.1c, bit for bit, tick for tick. The fork drops byte-matching
and network compatibility with 3.1c clients; it never drops conformity.

The plan, its decisions and its order are in issue #2 and its sub-issues. Read
#2 before your first issue. #1 is the mod-support design (quirk flags, Lua
hooks); its quirk flags are here, and the rest comes in Milestone 3.

**You are a spec writer, never an implementer.** Anyone who has read this
repository's source can't write implementation code for ozgb/btm. You may
push specs, data kit imports, CI and tooling there, never engine code.

## Words used here

- **Reference:** the `reference` branch (cut from `moddable` at 875d19d5),
  compiled with Visual C++ 5.0 and built by `uv run tools/reference.py
  --traces`. With the test harness from #3 it is 3.1c's game logic, and it is
  what conformity is measured against.
- **Traces:** per-tick, per-phase hashes of the game state from a test-mode run
  (#3). Two builds conform when their traces are identical.
- **Gate:** the checks a change must pass before it merges. The issue says
  which; conformity is always one of them.
- **Seam:** the function table a subsystem is called through (#8). Subsystems
  reach each other only through seams.

## 1. Check the setup

Work in a clone of `ozgb/byte-tactics-moddable`, with `origin` pointing at it
(`git remote get-url origin`). The base branch is `moddable`:
`tools/worktree.sh` branches from `origin/moddable`, and pull requests target
it. Upstream Byte Tactics has no `moddable` branch.

```sh
gh auth status
clang-cl --version                  # must report 22.1.8
ls toolchain/msvc5-sp3/INCLUDE toolchain/msvc5-sp3/LIB orig/TotalA.exe
uv run tools/recordings.py fetch    # the presentation recordings (release assets, not in git); tools/worktree.sh runs it
```

A first-time setup follows `CONTRIBUTING.md`. If any check fails, stop and
tell the human.

## 2. Pick an issue

Take the first available issue `tools/available.py` lists. It prints #2's
"Priority now" in its order, then every other open issue that isn't
`parked`, oldest first (#2, "What is claimable"), each marked available or
with the reasons it isn't: closed, claimed, blocked by #N, `needs-grooming`,
`needs-human`, a tracker, or a parent with open sub-issues (a parent is never
available).

```sh
uv run tools/available.py               # the list, ending "First available: #N"
uv run tools/available.py --lane 1043   # only sub-issues of these parents, at any depth (default $BT_LEAD_LANE)
uv run tools/available.py --check <N>   # one issue; exit 0 when it is available
```

Claim it, then work in your own copy. Your lead name is `$BT_LEAD_NAME`, or
`lead` when it is unset (`docs/team.md`, "More than one lead"):

```sh
uv run tools/available.py --check <N>   # again, just before claiming: stop unless it exits 0
gh issue edit <N> --add-assignee @me
gh issue comment <N> --body "Lead: Claimed by <tool> / <model>, lead <name>. Branch issue-<N>."
uv run tools/available.py --holder <N>  # exit 0 when your claim is the earliest standing one
cd "$(tools/worktree.sh <N>)"
```

When `--holder` names another lead, its claim came first: comment
`Lead: Released, lead <name>.` and stop. Unassign yourself only when the
issue has more than one assignee: with one, it is that lead's too (the two
leads share an account).

Keep scratch files in `build/scratch/<N>/`. If you stop before finishing,
comment `Lead: Released, lead <name>.` on the issue and unassign yourself.

## 3. Do the issue

Each issue's tasks, CI checks and "Done when" are the specification. Do what
it asks, and finish every task or list it under "Left out" in the pull
request. Work the issue doesn't cover, on code you already change, goes in
the same pull request under "Also done" when it needs no new decision; every
pull request costs a gate run, so don't defer it to a new issue
(`docs/team.md`, "Issue size").

While you work, keep to the plan's boundaries. CI enforces each one as its
issue lands:

- Game logic is deterministic. It reads time only as ticks and draws random
  numbers only from the game-logic streams (#3).
  `tools/determinismlint.py` checks this on the lines a change adds, in CI.
- Game state lives in the shared state block (#7). A module keeps nothing
  between ticks outside it.
- Subsystems call each other through seams (#8), and nothing else
  (#386 checks this at link time).
- Platform calls go through the host interface (#24).
- A change in behaviour is either a bug or a quirk flag that is off by default
  (#1). With every flag off, traces match the reference.

When the plan looks wrong for your issue, say so in a comment on the issue and
let the maintainer decide, or consult the human on a major architecture
decision (`docs/team.md`), rather than working around it.

## Play-test bugs on ozgb/btm

`Playtest:` issues on ozgb/btm come from `btm-playtest`. Sort each one by what
could show it:

- **A conformity bug** (the reference behaves otherwise at 640x480) is fixed in
  two steps. First, a scenario here that shows the reference's behaviour and
  that btm's current build fails; when a stored scenario already fails on it,
  no new scenario is needed. Second, a new implementer session on btm (the
  `spec-writer` skill, "6. The implementer") with that scenario as its failing
  case, and the spec corrected where it was silent or wrong. The issue here
  links the btm issue, and the btm issue is closed when the implementer's pull
  request merges.
- **A btm-only bug** (no reference behaviour can show it, as in btm's own
  window host, scaling, input delivery or load sizes) stays on btm and is fixed
  there. The issue here, if one was filed, says so on the btm issue and closes.
- When the reference can't show the bug (say, it happens only at a screen size
  test mode doesn't run), that is a question for the maintainer, not a btm-only
  verdict.

## 4. Pass the gate

Run every check the issue names. The gate for a change to game code is
identical traces for the gate tier (or the full scenario suite, see
below) on the modern build:

```sh
export WINEARCH=win64
cmake -S . -B build/modern -G Ninja -DCMAKE_TOOLCHAIN_FILE=cmake/clang-cl-i686.cmake   # once
cmake --build build/modern
cmake --build build/modern --target wasm_runtime    # needs cargo: the wasmtime DLL and modules
uv run tools/reference.py --check --tier --exe build/modern/TotalA.exe --game-dir ~/.ta   # the pull request gate
uv run tools/reference.py --check --both-modes --exe build/modern/TotalA.exe --game-dir ~/.ta   # every scenario, WASM and native modules
```

Never build `build/modern` with `BT_NO_ORIG` set: it places every `ENTRY:` alias at offset 0 of its function, and the gate and play-test tools refuse the exe (it is for CI, which has no `orig/TotalA.exe`).

The tier is a short list of scenarios that covers almost all the code the full
suite does; it must report every tier scenario equal. It is the gate of every
change the gate applies to, the state block layout, the host interface and
platform code included. The full `--check` is the gate instead only when a
change regenerates the stored reference data (`reference/` traces, sounds, UI
logs, frames or saves, or the trace format; `reference/README.md`, "When the
full suite is the gate"). The play-tests (`tools/playtest.py` smoke, full, mp
and music) are not part of a pull request's gate: they run with the full
`--check` on `moddable` nightly, when a merge since the last run needed the
gate (`uv run tools/fullgate.py due` exits 1), and the maintainer reports them
in the `Full gate on <sha>` comment on #632. #286 is what they catch, and the
trade is speed for a later catch. A nightly failure is fixed afterwards, not by
freezing merges: the maintainer files it at once as an issue, never `parked`,
first in #2's "Priority now", with the failing scenario or play-test and the
merges since the last pass; merges continue, and the next nightly run must
pass. `--both-modes` plays each scenario in WASM and with native modules in one pool and passes only when
both equal; every game of a `--check` holds one of the machine's run slots, so gates share the
machine's slots, and a second `--check` waits only for a gate with the same cache key (`--no-lock` takes
no slot and no key lock, for runs that are not gates). Run either on a fresh prefix (remove
`build/playtest/prefix` first). `reference/README.md`, "Gate", says which
changes need a gate. Say in the pull request which one you ran.

A change that can alter a seam call (the harness's view fill, a seam's callers, a
scenario) also runs `uv run tools/replay.py --check --exe build/modern/TotalA.exe
--game-dir ~/.ta` on the recordings it can reach, or on all of them, and the pull
request reports the result. With scenario names (`... --game-dir ~/.ta <scenario>`)
it plays only the stored recordings of those scenarios, and a name with none is an
error; `--subsystem` narrows it further. CI catches only a scenario edit that leaves its
recording unchanged (`tools/replaystale.py`); a change in what code calls through a
seam shows only when the game is played.

Pull requests do not regenerate `docs/subsystems.md` or the count table of
`docs/state.md`, and CI does not check them there. After each push to
`moddable`, the `Regenerate docs` workflow regenerates both
(`tools/subsystemsdoc.py --write`, `tools/stateclasses.py --counts-write`) and
opens or updates one pull request, `bot/regen-docs`, that carries them. A
pull request that changes the reasons of `data/coverage.csv` still edits the
reason lists of `docs/subsystems.md` to match, since the bot cannot write them,
and CI checks those lists on every pull request
(`tools/subsystemsdoc.py --check-names`).

A passing `--check` is cached in `~/.cache/bt-gate/`, keyed on the exe, the runtime files, `reference/` and the gate tools; a
repeat on the same inputs reports `cached pass from <date> at <commit>` and counts as a gate run (write "cached" in the pull
request). `--no-cache` plays anyway.

**When traces diverge**, the divergence report names the first tick, phase and
field that differ. Find the smallest part of your change that causes it, and
fix that part. Only report a check as passing when you ran it and it passed.

**When a change touches the reference build** (the harness in #3, the
bit-exact maths in #4), it lands on the `reference` branch too: see
`reference/README.md`. The matching rules apply there, and the matching guides
(`docs/agent-guide.md`, `docs/c2-regalloc.md`) are on `main` (frozen at
upstream's 8aad1812).

## 5. Open a pull request

```sh
git fetch origin moddable && git rebase origin/moddable
# re-run the gate
git push -u origin issue-<N>      # git-safe push, in the bwai sandbox
gh pr create --repo ozgb/byte-tactics-moddable --base moddable --title "<Type>: <Subject>" --body-file <file>
```

Rebase only before the first push. Once the branch is pushed, bring in
`moddable` by merging `origin/moddable` into it: a rebase needs a force-push,
and `git-safe push` (the only push in the
[bwai sandbox](https://github.com/ozgb/bubblewrap-ai) the roles run in) refuses
anything but a fast-forward.

The body:

```
Closes #<N>

Model: <tool> / <model>
Lead: <name>

Checks:
- <each check the issue names>: <result>

Also done:
- work outside the issue, on code it already changes (or "none")

Left out:
- what the issue asked for that you did not do, and why (or "none")
```

`Lead: <name>` is your lead name, as in your claim: it is how a lead finds
its own pull requests (`tools/available.py --prs`). `Closes #<N>` is what
unblocks the issues waiting on yours. Open one pull request per issue, or one
for several issues that share files and a gate, with a `Closes` line for
each.

## Comments in code

The code is its own documentation: names, types and tests carry what it does,
and the commit message and pull request carry why it changed. A comment takes
one of three forms:

1. `// TODO(#123): what is left to do`, where #123 is an open issue.
2. A one-line doc comment on each function and type of a published interface:
   the subsystem interface headers (#8) and the host interface (#24). Modders
   read these without reading the engine.
3. `// FUNCTION: 0x4b6c30` address markers, which tie a function to the
   reference so a trace divergence can be looked up there.

The lint also allows the `GLOBAL:`, `ENTRY:` and `FLAGS:` lines, because tools
and the build read them as input, not commentary: `tools/sources.py` reads
`GLOBAL:`, `tools/aliases.py` and `tools/rename.py` read `ENTRY:`, and
`CMakeLists.txt` and `tools/rename.py` read `FLAGS:`. `FUNCTION:` markers are
read by `tools/sources.py`, `tools/rwsets.py` and `tools/rename.py`.

Code that looks wrong but is deliberate, such as a 3.1c quirk, is documented by
a quirk flag whose name says what it does (#1), or by a `TODO(#n)` pointing at
the issue that will add one.

`tools/commentlint.py --all` checks this in CI, on every line of the tree.
`tools/stripcomments.py` removes every comment the lint rejects.

## Writing style

These apply to commit messages, pull requests, issue comments and the
published interface docs.

- Use commas, colons or parentheses where an em dash might go.
- Commit messages are `<Type>: <Subject>`, where Type is one of Add, Fix,
  Update, Bump, Remove, Optimize, Merge, Refactor, Reformat or Docs. The
  subject is imperative, capitalised, at most 50 characters, with no full
  stop.
- End every commit message with `Assisted-by: <agent>:<model>` (for example
  `Assisted-by: Claude:claude-opus-5-5`). This is the only attribution line;
  commits and pull requests carry no Co-Authored-By or "Generated with" lines.
- Run Python through `uv run`, never `python` directly.
