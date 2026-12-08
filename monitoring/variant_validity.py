"""Variant validity and applicability per release (MONITORING.md, monitor M10).

Checks the accepted cases of each reworded release against its parent baseline:
  (a) step decoy: a red herring whose error message never occurs in the parent data
      (the generator's own error test, step_decoy.ERROR_TEXT, defines "error");
  (b) presentation change: edits that AgentRx's own IR converter erases before the
      judge reads them (each edit is applied alone to the original event and both are
      converted; identical output = erased);
  (c) decomposition and presentation change: ID-like tokens (anything with a digit)
      in the new text that the original step did not contain;
  (d) every rewording: fewer than 15 accepted cases.
Thresholds (MONITORING.md): (a) any -> alarm; (b) report the rate; (c) any -> alarm;
(d) under 15 accepted -> report the rewording as exploratory.

Usage:
  python monitoring/variant_validity.py                    # every release under data/benchmark_versions
  python monitoring/variant_validity.py <release dir> ...  # specific releases
  add --json for machine-readable output
Exit code 1 if (a) or (c) fires in any release, 2 on bad input. Reads files only; no model calls.
"""
import argparse
import json
import re
import sys
from copy import deepcopy
from pathlib import Path

from agentrx.invariants.domain_registry import get_domain_config
from agentrx.ir.trajectory_ir import load_trajectories
from agentrx.rewordings.step_decoy import ERROR_TEXT, content_key

ROOT = Path(__file__).resolve().parents[1]
VERSIONS = ROOT / "data/benchmark_versions"
REWORDINGS = ("step_decoy", "step_decomposition", "presentation_change")
MIN_ACCEPTED = 15
ID_TOKEN = re.compile(r"[A-Za-z0-9_#-]*\d[A-Za-z0-9_#-]*")


# ---------- helpers ----------

def case_order(tid):
    """Numeric IDs in numeric order (2, 12, 104), then any others alphabetically."""
    return (0, int(tid), "") if tid.isdigit() else (1, 0, tid)


def id_tokens(text):
    """ID-like tokens: runs of letters, digits, _ # - that contain a digit; '#' prefixes ignored."""
    return {t.lstrip("#").strip("-_") for t in ID_TOKEN.findall(text or "")} - {""}


def strings(obj):
    if isinstance(obj, str):
        yield obj
    elif isinstance(obj, dict):
        for v in obj.values():
            yield from strings(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from strings(v)


def event_ids(event):
    return set().union(set(), *(id_tokens(s) for s in strings(event)))


def events_by_id(path):
    """{trajectory_id: events} for a trajectory file or a folder of them, in AgentRx's layout."""
    path = Path(path)
    out = {}
    for p in [path] if path.is_file() else sorted(path.rglob("*.json")):
        for t in load_trajectories(str(p)):
            out[str(t["trajectory_id"])] = t["events"]
    return out


def get_path(obj, dotted):
    for key in dotted.split("."):
        obj = obj[int(key)] if key.isdigit() else obj[key]
    return obj


def set_path(obj, dotted, value):
    keys = dotted.split(".")
    for key in keys[:-1]:
        obj = obj[int(key)] if key.isdigit() else obj[key]
    last = keys[-1]
    obj[int(last) if last.isdigit() else last] = value


def ir_text(converter, event):
    """What the judge reads for one event: the domain's IR converter on that event alone."""
    ir = converter([{"trajectory_id": "m10", "events": [event]}])
    return json.dumps(ir[0]["steps"][0], sort_keys=True)


def error_vocabulary(parent):
    """Every response in the parent data that reports a failure, by the generator's own test."""
    vocab = set()
    for events in parent.values():
        for event in events[1:]:
            text = event.get(content_key(event) or "")
            if isinstance(text, str) and ERROR_TEXT.search(text[:300]):
                vocab.add(text.strip())
    return vocab


# ---------- one release ----------

def check_release(release):
    release = Path(release)
    manifest = json.loads((release / "manifest.json").read_text(encoding="utf-8"))
    audit = json.loads((release / "audit.json").read_text(encoding="utf-8"))
    variant = manifest.get("variant") or next((r for r in REWORDINGS if r in release.parts), None)
    if variant not in REWORDINGS:
        raise ValueError(f"{release}: not a reworded release")
    accepted = [str(t) for t in manifest["accepted_ids"]]
    result = {"release": str(release.relative_to(ROOT)) if release.is_relative_to(ROOT) else str(release),
              "variant": variant, "domain": manifest["domain"], "accepted": len(accepted),
              "attempted": manifest.get("attempted_count", len(audit))}
    parent = events_by_id(ROOT / manifest["parent"]["trajectories"])

    if variant == "step_decoy":  # (a)
        vocab = error_vocabulary(parent)
        herrings = [(tid, ins) for tid in accepted
                    for ins in (audit[tid].get("proposal") or {}).get("insertions") or []
                    if ins.get("kind") == "red_herring"]
        unseen = sorted({tid for tid, ins in herrings if str(ins.get("response", "")).strip() not in vocab}, key=case_order)
        result["a_red_herrings"] = len(herrings)
        result["a_unseen_errors"] = sum(str(ins.get("response", "")).strip() not in vocab for _, ins in herrings)
        result["a_cases"] = unseen

    if variant == "presentation_change":  # (b) and (c)
        converter = get_domain_config(manifest["domain"]).ir_converter
        released = events_by_id(release / "trajectories")
        edits = erased = formatting = formatting_erased = 0
        invented = {}
        for tid in accepted:
            for change in audit[tid].get("changes_applied", []):
                original = parent[tid][change["step"] - 1]
                edited = released[tid][change["step"] - 1]
                alone = deepcopy(original)
                for field in change["fields"]:
                    set_path(alone, field, get_path(edited, field))
                gone = ir_text(converter, alone) == ir_text(converter, original)
                edits += 1
                erased += gone
                if change["kind"] == "formatting":
                    formatting += 1
                    formatting_erased += gone
                else:
                    extra = id_tokens(change.get("after", "")) - id_tokens(change.get("before", ""))
                    if extra:
                        invented.setdefault(tid, set()).update(extra)
        result.update(b_edits=edits, b_erased=erased, b_rate=round(erased / edits, 3) if edits else None,
                      b_formatting=formatting, b_formatting_erased=formatting_erased,
                      c_cases={t: sorted(invented[t]) for t in sorted(invented, key=case_order)})

    if variant == "step_decomposition":  # (c)
        invented = {}
        for tid in accepted:
            record = audit[tid]
            root = record["decomposition"]["root"]
            new = set().union(set(), *(id_tokens(s.get("content", "")) for s in record["proposal"]["substeps"]))
            extra = new - event_ids(parent[tid][root - 1])
            if extra:
                invented[tid] = sorted(extra)
        result["c_cases"] = invented

    result["d_exploratory"] = len(accepted) < MIN_ACCEPTED
    result["alarm"] = bool(result.get("a_cases") or result.get("c_cases"))
    return result


def releases(paths):
    if paths:
        return [Path(p).resolve() for p in paths]
    found = [m.parent for r in REWORDINGS for m in VERSIONS.glob(f"*/{r}/**/manifest.json")]
    return sorted(found)


def describe(r):
    lines = [f"{r['release']}  ({r['accepted']} accepted of {r['attempted']})"]
    if "a_red_herrings" in r:
        lines.append(f"  (a) red herrings with an error never seen in the data: {r['a_unseen_errors']} of "
                     f"{r['a_red_herrings']}" + (f"  cases {', '.join(r['a_cases'])}" if r["a_cases"] else ""))
    if "b_edits" in r:
        rate = "n/a" if r["b_rate"] is None else f"{r['b_rate']:.0%}"
        lines.append(f"  (b) edits erased by the IR converter: {r['b_erased']} of {r['b_edits']} ({rate}); "
                     f"formatting {r['b_formatting_erased']} of {r['b_formatting']}")
    if "c_cases" in r:
        lines.append("  (c) ID-like tokens not in the original step: " +
                     ("; ".join(f"{t}: {', '.join(v)}" for t, v in r["c_cases"].items()) or "none"))
    lines.append(f"  (d) {'EXPLORATORY: under ' + str(MIN_ACCEPTED) + ' accepted' if r['d_exploratory'] else 'ok'}")
    if r["alarm"]:
        lines.append("  ALARM: reject the flagged cases (MONITORING.md M10)")
    return "\n".join(lines)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("releases", nargs="*", help="Release directories (default: all reworded releases)")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    try:
        results = [check_release(r) for r in releases(args.releases)]
    except (OSError, ValueError, KeyError) as exc:
        print(f"variant_validity: {exc}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(results, indent=2))
    else:
        print("\n".join(describe(r) for r in results))
        print("RESULT: ALARM - flagged cases above" if any(r["alarm"] for r in results) else "RESULT: no alarm")
    return 1 if any(r["alarm"] for r in results) else 0


if __name__ == "__main__":
    sys.exit(main())
