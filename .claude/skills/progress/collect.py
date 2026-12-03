"""Writes data.json for the clean-room progress page: one conduit per module, from this repo to ozgb/btm."""

import base64
import json
import re
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

SITE = Path(__file__).resolve().parents[3]
ROOT = Path(subprocess.run(["git", "-C", str(SITE), "rev-parse", "--path-format=absolute", "--git-common-dir"],
                           capture_output=True, text=True, check=True).stdout.strip()).parent
BTM = "ozgb/btm"
HERE = "ozgb/byte-tactics-moddable"
RECENT = timedelta(hours=48)

FOUNDATIONS = [
    dict(id="core", label="Engine core", spec="engine-core.md", btm_dir="core", issue=1207,
         heads=["spec-engine-core", "impl/engine-core"], kit="core gate"),
    dict(id="runtime", label="Runtime", spec="runtime.md", btm_dir="runtime", issue=None,
         heads=["runtime-spec"], kit="runtime vectors"),
    dict(id="files", label="Data loading", spec=None, btm_dir="files", issue=None,
         heads=["import-nanolathe", "files-port", "files-formats"], kit="files gate", spec_by_import="import-nanolathe"),]
# Parts of #1284. The four presentation parts fill one `presentation` module by section; the gate
# is #1286. The host's rasteriser is judged by its own raster group, written in #1291.
PRESENTATION = [
    ("battle", "Battle view", 1287, "presentation-battle", "presentation", 1286),
    ("interface", "In-game interface", 1288, "presentation-interface", "presentation", 1286),
    ("frontend", "Frontend & dialogs", 1289, "presentation-frontend", "presentation", 1286),
    ("sound", "Sound & music", 1290, "presentation-sound", "presentation", 1286),
    ("host_display", "Host display & input", 1291, "host-display", None, 1291),
]
WHOLE_GAME = 1292
# Function counts from #1284. `src/ingame` and the small folders are split between the parts, so
# they count only once every part is merged.
SIZE_TOTAL = 1430
SIZES = {"sound": 137, "battle": 382, "interface": 318, "frontend": 347}
SUBSYSTEMS = [
    ("wind_meteors", "Wind & meteors", None),
    ("economy", "Economy", 1201),
    ("targeting", "Targeting", 1202),
    ("los_radar", "LOS & radar", 1189),
    ("mission", "Mission", 1190),
    ("pathfinding", "Pathfinding", 1191),
    ("map", "Map", 1192),
    ("players", "Players", 1193),
    ("features", "Features", 1194),
    ("ai", "AI", 1195),
    ("weapons", "Weapons", 1196),
    ("scripts", "Scripts", 1197),
    ("movement", "Movement", 1198),
    ("orders", "Orders", 1199),
    ("units", "Units", 1200),
]


def gh(*args):
    out = subprocess.run(["gh", *args], capture_output=True, text=True)
    if out.returncode:
        return None
    return json.loads(out.stdout) if out.stdout.strip() else None


def ts(s):
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


FENCE = re.compile(r"^```.*?^```", re.M | re.S)
PROGRESS = re.compile(r"^<!-- progress (\{.*\}) -->$", re.M)
STAGES = ("source-review", "completeness", "gate")


TRUSTED_ASSOCIATIONS = ("OWNER", "COLLABORATOR")


def trusted_poster(comment):
    return comment.get("author_association") in TRUSTED_ASSOCIATIONS


def comments(issue):
    out = subprocess.run(["gh", "api", f"repos/{HERE}/issues/{issue}/comments?per_page=100", "--paginate",
                          "--jq", ".[] | @json"], capture_output=True, text=True)
    if out.returncode:
        return None
    return [json.loads(line) for line in out.stdout.split("\n") if line.strip()]


def progress_line(text, part):
    try:
        p = json.loads(text)
    except ValueError:
        return None
    if not isinstance(p, dict) or p.get("part") != part or p.get("stage") not in STAGES:
        return None
    if not isinstance(p.get("head"), str) or not re.fullmatch(r"[0-9a-f]{7,40}", p["head"]):
        return None
    if p["stage"] == "gate":
        if not all(isinstance(p.get(k), int) and not isinstance(p.get(k), bool) for k in ("equal", "of")):
            return None
        if not 0 <= p["equal"] <= p["of"]:
            return None
        return {"head": p["head"][:7], "equal": p["equal"], "of": p["of"]}
    if not isinstance(p.get("round"), int) or isinstance(p.get("round"), bool) or p["round"] < 1:
        return None
    return {"head": p["head"][:7], "round": p["round"]}


def progress(issue, part):
    found = {}
    found_comments = comments(issue)
    if found_comments is None:
        sys.exit(f"collect: could not read the comments of #{issue}; data.json is left as it was")
    for c in sorted(found_comments, key=lambda c: c["created_at"]):
        if not trusted_poster(c):
            continue
        for m in PROGRESS.finditer(FENCE.sub("", (c.get("body") or "").replace("\r\n", "\n"))):
            line = progress_line(m.group(1), part)
            if line:
                stage = json.loads(m.group(1))["stage"]
                found[stage] = {**line, "at": c["created_at"], "url": c["html_url"]}
    return found


def blockers(issue):
    deps = gh("api", f"repos/{HERE}/issues/{issue}/dependencies/blocked_by")
    if deps is None:
        return None
    return [{"number": d["number"], "title": d["title"], "url": d["html_url"], "claimed": bool(d["assignees"]),
             "state": d["state"]}
            for d in deps]


def still_open(deps):
    return None if deps is None else [d for d in deps if d.pop("state") == "open"]


def spec_pin(name):
    meta = gh("api", f"repos/{BTM}/contents/specs/{name}")
    if meta is None:
        return None
    text = base64.b64decode(meta["content"]).decode()
    pins = [int(n) for n in re.findall(r"interfaces-v(\d+)", text)]
    return max(pins) if pins else 0


def main(out):
    now = datetime.now(timezone.utc)
    prs = gh("pr", "list", "-R", BTM, "--state", "all", "--limit", "200",
             "--json", "number,headRefName,state,isDraft,updatedAt,title,url") or []
    specs = {e["name"] for e in gh("api", f"repos/{BTM}/contents/specs") or []}
    dirs = {e["name"] for e in gh("api", f"repos/{BTM}/contents") or [] if e["type"] == "dir"}
    milestones = {}
    for n in (2, 180):
        s = gh("api", f"repos/{HERE}/issues/{n}", "--jq", ".sub_issues_summary") or {}
        milestones[str(n)] = {"done": s.get("completed", 0), "total": s.get("total", 0)}
    recordings_route = (gh("issue", "view", "1209", "-R", HERE, "--json", "state") or {}).get("state") == "CLOSED"
    tag = subprocess.run(["git", "-C", str(ROOT), "tag", "-l", "interfaces-v*", "--sort=-v:refname"],
                         capture_output=True, text=True).stdout.split()
    latest = int(tag[0].split("v")[-1]) if tag else 0

    core_pin = spec_pin("engine-core.md") or 0

    def matching(heads):
        return [p for p in prs if any(p["headRefName"] == h or p["headRefName"].startswith(h + "-") for h in heads)]

    def row(r):
        mine = matching(r["heads"])
        live = [p for p in mine if p["state"] == "OPEN" and now - ts(p["updatedAt"]) < RECENT]
        spec_prs = [p for p in mine if not p["headRefName"].startswith("impl/")]
        impl_prs = [p for p in mine if p["headRefName"].startswith("impl/")]

        if r.get("spec_by_import"):
            spec = "done" if any(p["headRefName"] == r["spec_by_import"] and p["state"] == "MERGED" for p in mine) else "none"
            pin = None
        elif r["spec"] in specs:
            pin = spec_pin(r["spec"])
            spec = "done" if (pin or 0) >= core_pin else "stale"
        else:
            pin = None
            spec = "none"
        if spec != "done" and any(p in live for p in spec_prs):
            spec = "active"
        elif spec == "none" and any(p["state"] == "OPEN" for p in spec_prs):
            spec = "draft"

        issue = None
        if r["issue"]:
            i = gh("issue", "view", str(r["issue"]), "-R", HERE, "--json", "number,title,state,assignees,url")
            if i:
                issue = {"number": i["number"], "title": i["title"], "url": i["url"],
                         "claimed": bool(i["assignees"]), "state": i["state"]}
                if issue["claimed"] and spec in ("none", "stale"):
                    spec = "active"

        merged_impl = any(p["state"] == "MERGED" for p in impl_prs)
        if merged_impl and (r["btm_dir"] is None or r["btm_dir"] in dirs):
            impl = "built"
        else:
            impl = "none"
        if any(p in live for p in impl_prs) or (r.get("spec_by_import") and any(p in live for p in mine)):
            impl = "active" if impl == "none" else "building"
        elif impl == "none" and any(p["state"] == "OPEN" for p in (mine if r.get("spec_by_import") else impl_prs)):
            impl = "draft"

        kit = r["kit"]
        recs = r.get("recordings")
        kit_state = "ready" if kit else ("partial" if recs or r.get("kit_partial") else "none")
        return {
            "id": r["id"], "label": r["label"], "group": r["group"],
            "kit": kit_state, "kit_note": kit or r.get("kit_note") or ("%d recordings, gate route waits on #1209" % recs if recs else "no recordings"),
            "recordings": recs, "spec": spec, "spec_pin": pin, "impl": impl,
            "active": bool(live) or bool(issue and issue["claimed"] and issue["state"] == "OPEN"),
            "issue": issue,
            "prs": [{"number": p["number"], "title": p["title"], "state": p["state"], "url": p["url"],
                     "live": p in live} for p in sorted(mine, key=lambda p: -p["number"])[:4]],
        }

    rows = []
    for r in FOUNDATIONS:
        rows.append(row({**r, "group": "foundation"}))
    for name, label, issue in SUBSYSTEMS:
        recs = len(list((ROOT / "tests/replay" / name).glob("*"))) if (ROOT / "tests/replay" / name).is_dir() else 0
        kit = "scenario gate" if name == "wind_meteors" else ("recordings gate" if recordings_route else None)
        rows.append(row(dict(id=name, label=label, spec=f"{name}.md", btm_dir=name, issue=issue,
                             heads=[f"spec-{name.replace('_', '-')}", f"spec-{name}", f"impl/{name.replace('_', '-')}",
                                    f"impl/{name}"],
                             kit=kit, recordings=recs, group="subsystem")))

    part_issues = {p[2] for p in PRESENTATION}
    gates = {}
    for pid, label, issue, slug, btm_dir, gate in PRESENTATION:
        if gate not in gates:
            closed = (gh("issue", "view", str(gate), "-R", HERE, "--json", "state") or {}).get("state") == "CLOSED"
            parts = [] if closed else gh("api", f"repos/{HERE}/issues/{gate}/sub_issues") or []
            # Work on the gate happens in this repo, so it is lit from the gate's own parts.
            working = [p for p in parts if p["state"] == "open" and p["assignees"]]
            done = sum(p["state"] == "closed" for p in parts)
            gates[gate] = dict(
                closed=closed,
                note=(f"gate #{gate}: {done}/{len(parts)} parts done" if parts
                      else f"contract in the kit, gate waits on #{gate}"),
                active=bool(working),
                parts=[{"number": p["number"], "title": p["title"], "url": p["html_url"],
                        "claimed": bool(p["assignees"])} for p in working])
        g = gates[gate]
        r = row(dict(id=pid, label=label, spec=f"{slug}.md", btm_dir=btm_dir, issue=issue,
                     heads=[f"spec-{slug}", f"impl/{slug}"],
                     kit="presentation gate" if g["closed"] else None, kit_partial=True,
                     kit_note=g["note"], group="presentation"))
        r["kit_active"] = g["active"]
        r["gate_parts"] = g["parts"]
        r["active"] = r["active"] or g["active"]
        open_specs = [p for p in matching([f"spec-{slug}"]) if p["state"] == "OPEN"]
        if f"{slug}.md" in specs:
            r["spec_state"] = "merged"
        elif open_specs:
            r["spec_state"] = "draft" if all(p["isDraft"] for p in open_specs) else "open"
        else:
            r["spec_state"] = "none"
        deps = blockers(issue)
        # A blocker that is another part orders the build; every other one is something the kit owes.
        kit_deps = None if deps is None else [d for d in deps if d["number"] not in part_issues]
        total = None if kit_deps is None else len(kit_deps)
        gaps = still_open(kit_deps)
        r["kit_deps"] = None if gaps is None else {"total": total, "open": gaps}
        r["blocked_by"] = still_open(None if deps is None else [d for d in deps if d["number"] in part_issues])
        if gaps:
            r["kit"] = "partial"
            r["kit_note"] = f"{total - len(gaps)} of {total} kit prerequisites closed"
            r["kit_active"] = r["kit_active"] or any(d["claimed"] for d in gaps)
        if pid in SIZES:
            r["progress"] = progress(issue, pid)
        rows.append(r)

    final = gh("issue", "view", str(WHOLE_GAME), "-R", HERE, "--json", "state,assignees,url")
    whole = final and {"number": WHOLE_GAME, "url": final["url"], "state": final["state"],
                       "claimed": bool(final["assignees"]), "blocked_by": still_open(blockers(WHOLE_GAME))}

    # Kit issues that no part is formally blocked by would otherwise be missing from the panel.
    shown = part_issues | {WHOLE_GAME} | {d["number"] for r in rows for d in (r.get("kit_deps") or {}).get("open", [])}
    loose = [{"number": i["number"], "title": i["title"], "url": i["html_url"], "claimed": bool(i["assignees"]),
              "blocked_by": still_open(blockers(i["number"]))}
             for i in gh("api", f"repos/{HERE}/issues/1284/sub_issues?per_page=100") or []
             if i["state"] == "open" and i["number"] not in shown
             and "parked" not in [label["name"] for label in i["labels"]]]
    merged = [r["id"] for r in rows if r["id"] in SIZES and r["impl"] in ("built", "building")]
    size = {"total": SIZE_TOTAL, "merged": SIZE_TOTAL if len(merged) == len(SIZES) else sum(SIZES[i] for i in merged),
            "parts": merged}

    data = {"generated": now.isoformat(timespec="seconds"), "interfaces": latest, "core_pin": core_pin,
            "milestones": milestones, "rows": rows,
            "whole_game": whole, "presentation_size": size,
            "kit_loose": loose}
    Path(out).write_text(json.dumps(data, indent=1))
    print("wrote %s: %d conduits, %d lit" % (out, len(rows), sum(r["active"] for r in rows)))


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if not a.startswith("--root=")]
    for a in sys.argv[1:]:
        if a.startswith("--root="):
            ROOT = Path(a.split("=", 1)[1]).resolve()
    main(args[0] if args else SITE / "data.json")
