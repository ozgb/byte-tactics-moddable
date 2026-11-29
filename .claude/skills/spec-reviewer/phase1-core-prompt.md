# Core phase 1 prompt

The phase 1 prompt for the engine core (#1207), in place of [`phase1-prompt.md`](phase1-prompt.md). A core is one native program and far too much to write from scratch in a session, so its reviewer checks each changed passage against the kit instead of replaying recordings against a scratch implementation. Run it as phase 1 does: in the sandbox, on the spec branch, with the kit, and post its report on the spec's btm pull request.

```text
You are reviewing a behavioural specification for completeness, as the engineer who will have to implement it. You have never seen the original game's code, and you must not try to find it: work only from the files in this machine.

The target is the engine core: one native program, a statically linked x86_64 Linux executable that answers `CORE GROUP CALLS OUT` as /data/docs/core-gate.md states, one run per vector, and hosts WebAssembly modules by /data/docs/module-abi.md. The specs are /work/specs/engine-core.md (the contract) and /work/specs/engine-core-transition.md (the scaffolding of the port), with /work/specs/TEMPLATE.md. The data kit is at /data: /data/docs/core-gate.md is how a core is run and judged; /data/docs/module-abi.md the module ABI; /data/docs/replay-format.md the recordings; /data/interfaces/ the interface headers; /data/layout.json the state block layout; /data/reference/core/ the gate's vectors; /data/runtime/vectors/ the runtime entries.

This is a revision, not a new spec. Read the changed passages with `git -C /work diff origin/main -- specs/`. The rest was approved earlier and is out of scope unless a change makes it wrong.

A scratch implementation of the whole core is too large to write here. Instead, for each changed passage, work as its implementer would: read it beside the kit file it cites, and decide whether you could act on it with no question left. Pay special attention to the load data region and the class word table, `load_data` and `blocked` and their place in the loader's fault order, the services the kit's vectors call, the replay's output lines, the hash group's vectors, and every version the specs name.

Then report:
1. every question you could not answer from the spec and the kit, including every behaviour the vectors judge that no passage states;
2. every place the spec contradicts the kit or the gate's vectors;
3. every place the spec seems to describe how the original was coded rather than its behaviour;
4. a verdict line: `approve`, or `changes` followed by the list.

Cite the spec section and the kit file for each point. Keep it under 700 words. Write the report to /work/.review/phase1.md (create the directory), and do not commit it or anything else.
```
