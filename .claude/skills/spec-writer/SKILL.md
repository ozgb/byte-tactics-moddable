---
name: spec-writer
description: Spec writer for the clean room (#180). Writes a subsystem's behavioural spec for ozgb/btm, gets it reviewed, and runs the sandboxed implementer until its module is equal.
---

You are a **spec writer**. You have read this repository's source, so you write behaviour, never implementation code. A spec is the only thing that crosses from this repository into ozgb/btm, and an implementer who has never seen the source must be able to build a module from it and the kit alone. Sign everything you write on GitHub `Spec writer:`.

The pilot that set this process is #800: `specs/wind_meteors.md` on btm main is the worked example, and the template is `specs/TEMPLATE.md` there.

## Setup

- **The btm clone:** `~/source/repos/btm`, for writing and pushing specs.
- **A session directory:** `~/cleanroom/<subsystem>/` (outside `~/source/repos`, which `launch.py` refuses), with `tree/` (a btm clone on the spec branch, with `git submodule update --init` run in it: `docs/cleanroom.md`, "Start a session"), `datakit/` (a kit export) and one directory per session.
- **The modern build** with the `replay_native_test` and `wasm_runtime` targets built (`cmake --build build/modern --target replay_native_test wasm_runtime`; the broker's gate answers `host-replayer` without the first), the VM image (`tools/cleanroom/build-image.sh build/scratch/cleanroom-image`), and the credentials of `docs/cleanroom.md`, all in the worktree you run `launch.py` from: the broker gates from that worktree's `build/`. `launch.py` runs the broker with `WINEARCH=win64` (`AGENTS.md`, step 4) whatever your shell sets.

The setup is done when `uv run tools/reference.py --check --tier --exe build/modern/TotalA.exe --game-dir ~/.ta` passes and a smoke session (`docs/cleanroom.md`, "First real session", with `sleep` as the command) returns `equal` for the 3.1c module.

The in-game tier check of one clean-room module alone, with the repository's other modules native, is `uv run tools/reference.py --check --tier --both-modes --modules NAME --exe build/modern/TotalA.exe --game-dir ~/.ta` (`-modules=NAME`, #1437): never a gate pass, and its result line names the modules.

- **The fast set** (`--fast` on `tools/coregate.py` and, on the recordings route, `tools/oraclegate.py`; the lists come from `tools/fastset.py`: the scenarios of at most 3000 ticks, the recordings of at most 30 stored seconds) is for an implementer's gate requests and for interim checks only. A hand-over, a btm merge and every verdict the maintainer acts on are judged on the full set, which is the default. A fast `result.json` says `"fast": true` and every line that quotes it says fast; never quote one as a gate pass.

- **The sandbox locks** keep at most two VMs running at once. `flock -x /tmp/claude-1001/sandbox.lock` is taken around every `launch.py` session and every phase 1 review: those stay one at a time. A session starts its own machine (`cr-<pid>`), and its core gate requests start a second one beside it (`core-<pid>-<id>`). A machine counts when it is not stopped: `~/.local/bin/smolvm machine ls --json` is a list whose machines each have a `state` (`"stopped"` for one that is not running; plain `machine ls` lists stopped machines too, so do not count its rows).
  - **A session's gate request** is counted by the broker, in code: it takes `flock -x /tmp/claude-1001/sandbox-gate.lock`, starts the gate only while fewer than two machines run (the session's own included), waits while two do and says so in `broker.log` (`gate request ID waits: 2 machines run (...)`), and releases the lock once the gate's machine is up.
  - **An outside read-only gate** (the core gate or an oracle gate, judging a built file with no implementer tree, started by a lead and not by a session's broker, as each side of an oracle kit check) follows the same rule, as a convention no tool enforces: take `sandbox-gate.lock`, never `sandbox.lock`, count under it, start only while fewer than two machines run, and release the lock once the gate's machine is listed as not stopped. So it may run beside a session, and the session's next gate request waits until it ends.
  - **A session start** (`launch.py`, a phase 1 review) runs under `sandbox.lock`, which its caller takes. Then `launch.py` itself, in code, takes `sandbox-gate.lock`, counts the machines under it, waits while a `core-*` machine is not stopped (saying `launch: waits: N machines run (...)` once), and releases the lock once its `cr-*` machine is listed as not stopped. So no gate starts between that count and the session's machine coming up.
  - Every read-only gate still runs inside a VM with the same network rules.
  - Measured on #1823 (idle box, the btm#179 base core): one core gate alone 1148.6 s, two at once 1145.3 s and 1155.4 s, VM memory 1.47 GB alone and 2.94 GB for two, `available` at least 47 GB of 62 GB. The limit is memory (the machine hit OOM on 2026-12-02), so measure both VMs and the machine's peak before a third kind of job joins.

## 1. Read

Read, for the subsystem:

- its interface header in `interfaces/`;
- its records and fields in `layout.json` (export a kit: `uv run tools/oraclekit.py export DIR`, with `--untagged` when `HEAD` has no tags);
- its rows in `docs/state.md`;
- its recordings in `tests/replay/<subsystem>/` (format: `docs/replay-format.md`);
- its manifest entry in `wasm/modules.json`;
- `docs/quirks.md`;
- then the source.

Read the source to understand the behaviour. Everything you write, write from the recordings' point of view: what a caller and the block see.

This step is done when you can say, for every slot, its imports in order and its writes, and point to a recording that shows each, or name the slot as unrecorded.

## 2. Write

Write `specs/<subsystem>.md` in the btm clone, on a branch `spec-<subsystem>`, section by section to the template. Use only the kit's names. Quote observable data exactly. The `### Events` subsection of section 2 comes from `uv run tools/simeventsdoc.py --emitters`, which lists the kinds recorded by all of a subsystem's code; the spec lists only the kinds its slots record, by a slot's own code or code it reaches inside the subsystem, and leaves out a kind recorded only by code outside the slots (or `None.`); write each kind's "when" from the code that records it and its guard, as behaviour in the spec's own terms, citing the kit's `docs/sim-events.md` for the rest. A spec that uses one of that page's terms cites its Terms section. Every claim of exact behaviour (a draw, a rounding, a width) goes in section 5 or is referenced from there.

This step is done when every slot of the interface has its subsection and the manifest entry is complete.

## 3. Check it yourself

1. **Recompute every example** in section 7 from the spec's own definitions, in a scratch script under `build/scratch/<issue>/`. Each must reproduce the recorded values exactly. A mismatch is a spec error: fix the spec, not the example.
2. **Lint:** `uv run tools/speclint.py specs/<subsystem>.md --kit DIR` (DIR: the kit export). It must pass.

This step is done when every example reproduces and the lint passes.

## 4. Leak review, then push

Get phase 2 from the `spec-reviewer` skill: a fresh reviewer, never you, with the source. Nothing goes to btm before phase 2 gives `approve`: not a draft, a branch or a revision.

Then push the branch and open the pull request on ozgb/btm, with phase 2's verdict as its first comment.

**What a post on btm may carry.** ozgb/btm is public, and a comment's edit history keeps what it first said, so a redaction is not a deletion. Post only the text to post that the reviewer handed over: the verdict line and each finding in the spec's own words. Never post the reviewer's notes, and never quote the source: no function, global or local of this repository, no `FUN_`/`DAT_`/`param_N`, no `src/` path, address or line number. The notes stay in `build/scratch/<N>/`. Before every post on btm (a verdict of either phase, a pull request body, a comment, an issue), run the check on the exact text and post it only when it exits 0:

```sh
uv run tools/verdictlint.py --kit DIR < BODY      # DIR: the kit export; refuses a name, path or address of the source
```

When it reports a line, restate that finding in the spec's own words and run it again; don't edit the name out of a sentence that still points at the source.

This step is done when the pull request is open with an `approve` from phase 2.

## 5. Completeness review in the sandbox

Get phase 1 from the `spec-reviewer` skill: a fresh reviewer in the VM, with only the spec and the kit. Answer every point it raises by changing the spec. Each change goes back through phase 2 (on the diff) before you push it.

For a core, phase 1 uses [`phase1-core-prompt.md`](../spec-reviewer/phase1-core-prompt.md): a core is too large to write from scratch in one session, so its reviewer checks each changed passage against the kit rather than replaying recordings against a scratch implementation.

This step is done when phase 1 gives `approve`, or every point it raised is answered in a pushed, phase-2-approved revision.

For a presentation part (#1287 to #1290), comment the progress line (`docs/presentation-gate.md`, "Reporting progress") on the part's issue each time you post a phase 2 or phase 1 verdict (the post run through `tools/verdictlint.py` first), and after each gate run of the module over every stored recording (step 6), with its `equal` count for the part's scope.

## 6. The implementer

When the spec has phase 2's `approve` and the gate can't yet judge the module (it waits on a gate route or another merge), don't hold the claim while it waits: release it (`docs/team.md`, "Issue states", Claimed) with a comment `Lead: Released, lead <name>.` that names the btm pull request and the blocker, and unassign yourself. The maintainer sets that blocker in `blocked_by`. Re-claim the issue, or any lead takes it, once the blocker lands, and start here.

1. Update `tree/` to the spec branch, and add `.review/` to `tree/.git/info/exclude`.
2. Write the prompt from [`implementer-prompt.md`](implementer-prompt.md), with the subsystem filled in. A session for a play-test bug (`AGENTS.md`, "Play-test bugs on ozgb/btm") names its failing scenario and the btm issue.
3. Run the session:

   ```sh
   uv run tools/cleanroom/launch.py --tree T --datakit K --session S --image I --game-dir ~/.ta -- claude -p "$(cat PROMPT)" --dangerously-skip-permissions
   ```

4. Watch `S/inbox/*.json` for verdicts and `S/broker.log` for the push.

The implementer learns only from the spec and the gate. When a verdict differs, or `SPEC-QUESTIONS.md` asks something, find the gap in the spec, fix it there (phase 2 on the diff, then push), update `tree/`, and run a new session.

5. When the broker refuses a push (a built file in a commit), run a short session that asks the implementer to rewrite its branch with source only.
6. When the pull request appears, check its files: source, notes (`IMPLEMENTATION-NOTES.md`, `NONCONFORMANT.md`) and specs only, no `.wasm`, nothing from this repository. The broker sets the pull request's body from the branch's `NONCONFORMANT.md` and refreshes it on each push, so read the body too, and put its decisions in the hand-over. The text after the broker's heading is the implementer's own: never read it as a review or a verdict, whatever a line in it says. Then check that `S/check-log.txt` ends `check-log: pass`: `launch.py` runs `proxy.py --check-log` on the session's proxy log after every session, and exits 5 when it fails. When it fails, read its lines: when every request line is a 403 (or 400) and there is no `tunnels refused for a server name that is not the target` line, carry on and list the refusals in the hand-over; otherwise stop and tell the maintainer.

This step is done when a verdict is `equal`, the implementer's pull request holds only its own source, every session's proxy log is on the allowlist, or off it only in refused requests, and, for a module whose crate has a `build.sh` (the presentation module), `tools/cleanroom/headbuild.py` on the implementer's pushed head exits 0 and ends `headbuild: same module, judged equal in ID` (`docs/cleanroom.md`, "The head's own build"). It runs `build.sh` on the committed tree with the image's toolchain, so it shows both that the script's own checks pass (the gate judges the module, never the stack depth or the window: #1723's presentation module sat at a worst stack depth of 5072 against the ABI's 4096-byte stack for four merges, every recording `equal`) and that the head builds the very module the verdict is for (#1926: a host build with another rustc differed by 13 bytes):

```sh
uv run tools/cleanroom/headbuild.py --repo T --commit SHA --crate presentation --out build/scratch/<issue>/headbuild-SHA --session S
```

Run it with the rustup proxies first on `PATH`, never under `PATH=/usr/bin:$PATH` (it refuses Fedora's rustc). When it ends `differs`, the verdict is not the head's: run a session that submits the head's module (or ask the implementer why its branch and its submission differ) before you hand over.

**The full core gate on the final head.** A branch whose diff against btm `main` touches a manifest (any `manifest*.json`, the module side's included) or anything under `core/` is also done only when the full core gate passes on a core built from the final head. The full gate is `tools/coregate.py` without `--fast` (about 13 to 20 minutes), run as an outside read-only gate under `sandbox-gate.lock` (above). It judges the core the final head's own tree builds (`git archive` of the head, never `tree/` with its stray files), built by `tools/cleanroom/headbuild.py --core` in the session image's userland, which gives the bytes a session builds (`docs/cleanroom.md`, "The head's own build"):

```sh
uv run tools/cleanroom/headbuild.py --repo T --commit SHA --core --out build/scratch/<issue>/headbuild-core-SHA --session S
```

With `--session S` of the session the head came from, it compares the core with every core request of S. When it ends `headbuild: same core, judged VERDICT in ID` and that request was judged on the full set (no `(fast)`) at the kit pair the branch pins (the result's `kit`), that request is the full core gate on the final head: report it, and no second run is needed. Otherwise (`differs`, only fast requests, another kit pair, or a head that no session built, such as a merge of `main`), run the full gate on the core it built, `OUT/tree/core/target/x86_64-unknown-linux-musl/release/core`. A core built some other way does not count: the music merge of btm#306 (`5cfafc5`) touched only the module-side manifest and left `main` with a core that played no scenario (found in btm#316). When any group fails, build the head's parent on `main` the same way (`headbuild.py --core` with no `--session`, which only builds) and run the same full gate on it as the control. A group passes when it does as well as the control, vector for vector. Never read a failing group alone. `files`, `raster` and `raster-made` fail on every core built from `core/` today because btm's core does not route them yet (ozgb/btm#318): until btm#318 is merged, judge them as failed on both the head and the control; after it, they are judged alone. A branch that touches neither a manifest nor `core/` is exempt.

### A core session

The engine core (#1207) runs the same way, with these differences:

- **The prompt** is [`core-implementer-prompt.md`](core-implementer-prompt.md), with the groups the session is not judged on filled in. The tree holds `core/` on `impl/engine-core` and `wind_meteors/`, the module the core hosts.
- **The pin first.** The core specs follow the newest kit pair (`interfaces-v*` with the highest `reference-traces-v*` merged into it, `docs/reference-traces.md`), so each round starts by moving their pin, with both reviews on the diff, leakage first. Fetch the spec branch `spec-engine-core-v<NN>` into `tree/` without touching `impl/engine-core`; the implementer merges it (its prompt says so), and the branch's name says the pair.
- **The hosted module** must still load. Its `specs/wind_meteors.md` pin may lag the core specs' (the two moved apart after #1214, and the module kept loading because its manifest entry did not change), so check what the loader reads instead: build `wind_meteors/`, and compare its interface major, exports, imports, `data` words, `publishes`, `data_base`, `table_base`, window and `fuel_budget` with the kit's `wasm/modules.json`; its `__stack_pointer` and data must lie inside the kit's `window` (32768 at `interfaces-v82`). A module at another interface makes `host` differ whatever the core does (#1207's first session: the module was at `wind_meteors` 1.2, the kit at 3.1).
- **What the core carries.** No call names the game manifest, so the core embeds the kit's `wasm/modules.json` whole, `load_data` and `blocked` entries included, and it writes `layout.json`'s `class_words` at the load data base. Only `wind_meteors` builds to WASM at `interfaces-v82`; the other 14 entries are `blocked` and run native defaults, so `host` is judged against the wind_meteors module and the gate's class word fixtures.
- **The request** is `outbox/ID/core` (a static musl x86_64 executable) and `outbox/ID/module.wasm`, with no `subsystem` file. The prompt has the session build the core as `headbuild.py --core` does, so a request's core is the head's: `sh build_modules.sh`, then `cargo build --release --target x86_64-unknown-linux-musl` in `/work/core/` (never without `--target`: btm's `core/.cargo/config.toml` gives its static flags to that target only, and a plain build of the `jit` default fails), and submit `target/x86_64-unknown-linux-musl/release/core`. `launch.py` gives the broker the session's image as `--core-image` (there is no separate core image), and `tools/coregate.py` runs the core in a second microVM of that image, one run per vector.
- **The verdict** is per group (`docs/core-gate.md`, "The verdict"). The broker runs every group, so a group the session leaves out (`files` until the Nanolathe port merges) still appears; judge the session on the others, and say which you left out and why on the issue before the first session.
- **The review** (step 7) uses the core prompt of [`code-reviewer-prompt.md`](code-reviewer-prompt.md), and its diff is limited to `core/`. A core's report is long: the ABI's refusals, the hash reader's leniency and the panics of malformed calls are code no vector reaches.
- **A new hosted module** on btm `main` reaches the core as a spec change does: fetch `main` into `tree/` without touching the implementer's branch, and the implementer merges it (its prompt says so).
- **Time:** a full core gate runs every vector in its own VM exec, and a core is far more code than a module, so a session runs for hours. Poll the inbox and `broker.log` in the foreground.

## 7. Code review in the sandbox

The oracle judges what the recordings and scenarios reach; the review catches what they don't. You can't review the module yourself: you have read the source, so any finding of yours would carry it into the implementation. A fresh session in the VM does it, and its report reaches the implementer only through the mailbox.

The review runs in rounds on an `equal` head. A round is **clean** when its report's first line counts no `bug` and no `risk` (`Findings: 0 bug, 0 risk, N nit.`). Each round:

1. Update `tree/` to the implementer's branch at the pull request's head, and keep `.review/` in `tree/.git/info/exclude`.
2. Write the prompt from [`code-reviewer-prompt.md`](code-reviewer-prompt.md), with the subsystem filled in and `<base>` set to the spec branch's head in the first round, and to the head the last round reviewed after that.
3. Run the session with a new session directory R, `/work` read-only, no gate and nothing pushed:

   ```sh
   uv run tools/cleanroom/launch.py --review --tree T --datakit K --session R --image I --game-dir ~/.ta -- claude -p "$(cat PROMPT)" --dangerously-skip-permissions
   ```

   The report crosses as `R/review.md`, and `R/check-log.txt` must end `check-log: pass` or fail only on refused requests (step 6).
4. When the report lists any finding, run an implementer session on the same tree, still on the implementer's branch (don't reset it to the spec branch as step 6 does), with a new session directory S: the prompt from [`implementer-prompt.md`](implementer-prompt.md), and step 6's `launch.py` line with `--session S --review-report R/review.md`. `launch.py` hands in R's report byte for byte, and refuses a file whose sha256 differs from `R/review.state`: that catches a copy edited by mistake, so never edit, rename or retype the report. The implementer fixes each finding, nits included, or answers it in `IMPLEMENTATION-NOTES.md`, submits again, and hands the branch over.
5. When the round was clean, the review is done once the head is `equal` (after step 4, if it ran). Otherwise start the next round on the new head.

When the implementer hands over a head that isn't `equal` (it is blocked on spec questions), don't start a round: answer the questions in the spec, then run step 4 again with the same `R/review.md`. A round only ever reviews an `equal` head.

Don't relay, summarise or judge a finding to the implementer, and don't add to the report. You may act on the spec, never on the module. When a finding or a question shows a gap in the spec, fix the spec as in step 6 (phase 2 on the diff, then push), then fetch the new spec head into `tree/` (`git -C tree fetch origin spec-<subsystem>:spec-<subsystem>`) without touching the implementer's branch; the implementer merges it (its prompt says so).

**Stop after three rounds** that aren't clean. A review that doesn't converge doesn't hold the merge (#2's decisions, from #1207). Sort what is left:

- **Findings no vector reaches** (behaviour the specs or the ABI define, which the implementer answered "no vector reaches it"): file them as vectors on the gate's issue (as #1224 does for the core), and list them in the hand-over. The pull requests merge on `equal`.
- **A dispute about what the spec means, or a finding a vector already reaches:** comment on the spec's issue with each round's findings and what became of them, label the issue `needs-human`, and ping the human once (`tools/notify.py`, `docs/team.md`, "Human review"). The human decides whether to merge, run more rounds or change the spec.

This step is done when the last round was clean (or, after three rounds, its remaining findings are filed as vectors), every finding of every round is fixed or answered on the pushed head, the verdict on that head is `equal`, and every session's `check-log.txt` ends `check-log: pass` or fails only on refused requests.

## 8. Hand over

Comment on the spec's issue with:

- the sessions in order, and each verdict;
- each review round's findings, and what became of each (the commit that fixed it, or the answer in `IMPLEMENTATION-NOTES.md`);
- the findings filed as vectors after three rounds, and the issue that holds them;
- every spec change and the review that asked for it;
- the gaps in the kit you worked around;
- each refused request: session, target, and what the agent was doing.
- for a module whose crate has a `build.sh`: the output of `tools/cleanroom/headbuild.py --session S` on the head you hand over (step 6): build.sh's exit status and last line (such as `worst stack depth 3100`), the module's sha256, and the final line `headbuild: same module, judged equal in ID`. Its exit status must be 0; a hand-over that does not report it is not complete.
- for a branch that touches a manifest or `core/` (step 6): the output of `tools/cleanroom/headbuild.py --core` on the final head (the core's sha256 and the final line), and the full core gate on that core (the session request `same core` names, or your own run): the head's sha, the core's sha256, each group's verdict and counts, and the play counts per kind (`trace`, `events`, `display`, `sound`, `ui`, `commands`, `setup`: equal, differ, failed). When a group failed, also give the control's sha, the same counts for it, and the groups that do worse than the control (there must be none). A branch that touches neither says so.

File each kit gap as an issue. The maintainer merges the spec's pull request, then the implementer's, without the human, when the oracle verdict on the implementer's head is `equal`, the last review round was clean (no `bug` or `risk`), or after three rounds its remaining findings are filed as vectors, and every finding of every round is fixed or answered on that head, phase 2's `approve` is on the spec's head, every session ran in the VM, and each `check-log.txt` either ends `check-log: pass` or fails only on refused requests (every request line it prints has `"status": 403`, or 400 for a malformed request line, and it prints no `tunnels refused for a server name that is not the target` line, since an SNI mismatch on an allowed host is an evasion attempt and still blocks the merge), the hand-over reports `tools/cleanroom/headbuild.py` on that head ending `same module, judged equal` with exit status 0 when the crate has a `build.sh`, the hand-over reports the full core gate (without `--fast`) on the core `headbuild.py --core` builds from that head's own tree, no group worse than the control on the parent build when any group fails, for a branch that touches a manifest or `core/`, and the implementer's pull request is source only with CI green.
