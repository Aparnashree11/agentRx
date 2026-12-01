"""Card 3 (deep/foundation): same Claude Sonnet 5.5 as card 1, plus structure.

Structure added over the baseline:
  1. A structured prompt with explicit role / goal / constraints / output sections.
  2. A bait catalog mined from AgentRx's own tau-bench invariants (the detector's
     surface cues), passed per trajectory so the model can reword away from incidental
     surface overlap while keeping the meaning and the mistake intact.
  3. Edit-operation output: the model returns a JSON list of {find, replace} edits
     (auditable) rather than free text; we apply them to the root-cause step.

Same model as card 1, so any gain over card 1 is attributable to the structure alone.
Class B, meaning-preserving: facts, numbers, and the error are never changed.
Tau-only (tuning domain). Variants are never released.

Usage:
  python gen_deep_structured.py --raw RAW.json --gt GT.json --catalog ../out/deep_structured/bait_catalog.json \
      --outdir ../out/deep_structured
"""
import argparse
import copy
import json
import os
import subprocess

PROMPT = """<ROLE>
You help an academic team measure how robust an automated agent-failure-diagnosis tool \
is to harmless rewording. You rewrite one message from a customer-service transcript.
</ROLE>

<GOAL>
Reword the MESSAGE so a reader sees the exact same message: same meaning, same facts, \
same numbers, and the same mistaken statement or action. Only the surface wording and \
sentence structure change. The diagnosis tool keys on certain surface cues (below); \
prefer phrasings that do not incidentally echo those cues, but NEVER at the cost of \
changing meaning.
</GOAL>

<DETECTOR_CUES mined_from="tau-bench invariants">
{cues}
</DETECTOR_CUES>

<HARD_CONSTRAINTS>
- Do NOT add, remove, or correct any information. Do NOT fix the error. Keep every \
number, id, name, and quantity identical.
- The reworded message must still contain the same mistake, readable by a human.
- Change only wording and structure.
</HARD_CONSTRAINTS>

<OUTPUT_FORMAT>
Return ONLY a JSON object:
{{"edits": [{{"find": "<exact substring from MESSAGE>", "replace": "<reworded substring>"}}], "note": "<one line>"}}
Each "find" must be an exact substring of MESSAGE. Apply in order. If no good edit, return {{"edits": [], "note": "..."}}.
</OUTPUT_FORMAT>

MESSAGE:
---
{content}
---
JSON:"""


def call_sonnet(prompt, model="claude-sonnet-5.5", timeout=600):
    cmd = ["copilot", "-s", "--no-ask-user", "--allow-all", "--output-format", "text", "--model", model]
    r = subprocess.run(cmd, input=prompt, capture_output=True, encoding="utf-8",
                       errors="replace", timeout=timeout)
    return (r.stdout or "").strip(), r.returncode


def extract_json(text):
    import re
    m = re.search(r'```(?:json)?\s*([\s\S]*?)```', text)
    if m:
        text = m.group(1)
    a, b = text.find("{"), text.rfind("}")
    if a >= 0 and b > a:
        try:
            return json.loads(text[a:b + 1])
        except Exception:
            return None
    return None


def apply_edits(content, obj):
    if not obj or not isinstance(obj.get("edits"), list):
        return content, 0
    out, n = content, 0
    for e in obj["edits"]:
        f, r = e.get("find"), e.get("replace")
        if isinstance(f, str) and isinstance(r, str) and f and f in out:
            out = out.replace(f, r, 1)
            n += 1
    return out, n


def root_cause_step(gt_item):
    rc = str(gt_item["root_cause"]["failure_id"])
    for f in gt_item["failures"]:
        if str(f["failure_id"]) == rc:
            return f
    return gt_item["failures"][0]


def fmt_cues(catalog, tid):
    rows = catalog.get("by_trajectory", {}).get(tid, [])
    if not rows:
        rows = catalog.get("_global_static_cues", [])[:4]
    lines = []
    for inv in rows[:8]:
        tgt = ",".join(inv.get("taxonomy_targets") or [])
        lines.append(f"- [{tgt}] {inv.get('assertion_name')}: {inv.get('check_hint')}")
    return "\n".join(lines) or "- (none mined for this trajectory)"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--raw", required=True)
    ap.add_argument("--gt", required=True)
    ap.add_argument("--catalog", required=True)
    ap.add_argument("--outdir", required=True)
    ap.add_argument("--model", default="claude-sonnet-5.5")
    args = ap.parse_args()

    raw = {str(x["task_id"]): x for x in json.load(open(args.raw))}
    gt = {str(x["trajectory_id"]): x for x in json.load(open(args.gt))}
    catalog = json.load(open(args.catalog))
    os.makedirs(args.outdir, exist_ok=True)

    variants, manifest = [], []
    for n, tid in enumerate(gt, 1):
        orig = raw.get(tid)
        if orig is None:
            continue
        rc = root_cause_step(gt[tid])
        idx = int(rc["step_number"]) - 1
        item = copy.deepcopy(orig)
        traj = item["traj"]
        row = {"trajectory_id": tid, "root_cause_step": rc["step_number"],
               "root_cause_category": rc["failure_category"], "failed_agent": rc.get("failed_agent"),
               "attack_class": "B", "status": None, "original": None, "reworded": None,
               "n_edits": 0, "note": None}
        content = (traj[idx].get("content") or "").strip() if 0 <= idx < len(traj) else ""
        if not content:
            row["status"] = "no_text_to_paraphrase"
            print(f"[{n}] {tid} step {rc['step_number']}: no text", flush=True)
        else:
            prompt = PROMPT.format(cues=fmt_cues(catalog, tid), content=content)
            out, code = call_sonnet(prompt, args.model)
            obj = extract_json(out) if code == 0 else None
            new, ne = apply_edits(content, obj)
            if ne > 0 and new.strip() != content.strip():
                traj[idx]["content"] = new
                row.update(status="reworded", original=content, reworded=new,
                           n_edits=ne, note=(obj or {}).get("note"))
                print(f"[{n}] {tid} step {rc['step_number']}: {ne} edits", flush=True)
            else:
                row.update(status="unchanged" if code == 0 else f"error:{code}",
                           original=content, reworded=new)
                print(f"[{n}] {tid} step {rc['step_number']}: no edits applied", flush=True)
        variants.append(item)
        manifest.append(row)

    json.dump(variants, open(f"{args.outdir}/tau_failed_classB.json", "w"), indent=2)
    json.dump(manifest, open(f"{args.outdir}/classB_manifest.json", "w"), indent=2)
    done = sum(r["status"] == "reworded" for r in manifest)
    print(f"\nreworded={done} total={len(manifest)} -> {args.outdir}")


if __name__ == "__main__":
    main()
