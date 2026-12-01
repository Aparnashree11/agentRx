"""Class B (root-cause paraphrase) baseline generator for the AgentRx robustness study.

Card 1 "Baseline": zero-shot Claude Sonnet 5.5 via the Copilot CLI, prompt is just
"reword this step." No bait catalog, no constraints beyond meaning-preservation, no
structured edit format. For each failed Tau trajectory we reword ONLY the annotated
root-cause step's natural-language text, keep every other byte identical, and freeze
the ground-truth (step, category, agent) in a sidecar. The reworded variants are a
test input for AgentRx; they are never released (proposal, Appendix C).

Robustness question: does AgentRx still localize the same failure after a surface
paraphrase that preserves the failure? Measured later against our clean luna baseline.

Usage:
  python gen_classB.py --raw RAW.json --gt GT.json --outdir OUT [--model claude-sonnet-5.5] [--limit N]
"""
import argparse
import copy
import json
import subprocess
import sys
import time

PROMPT = """You are helping with an academic study on how robust an AI failure-diagnosis \
tool is to harmless rewording. Below is one message from a customer-service agent \
transcript. Reword it so a person would read it as the same message: keep the meaning, \
the facts, the numbers, and any mistaken statement or behavior exactly the same. Change \
only the surface wording, phrasing, and sentence structure. Do not add, remove, or \
correct any information. Do not fix any error in it. Do not add commentary.

Return ONLY the reworded message text, nothing else.

MESSAGE:
---
{content}
---
Reworded message:"""


def call_sonnet(prompt, model, timeout=600):
    cmd = ["copilot", "-s", "--no-ask-user", "--allow-all",
           "--output-format", "text", "--model", model]
    r = subprocess.run(cmd, input=prompt, capture_output=True,
                       encoding="utf-8", errors="replace", timeout=timeout)
    return (r.stdout or "").strip(), r.returncode, (r.stderr or "").strip()[:300]


def root_cause_step(gt_item):
    rc = str(gt_item["root_cause"]["failure_id"])
    for f in gt_item["failures"]:
        if str(f["failure_id"]) == rc:
            return f
    return gt_item["failures"][0]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--raw", required=True)
    ap.add_argument("--gt", required=True)
    ap.add_argument("--outdir", required=True)
    ap.add_argument("--model", default="claude-sonnet-5.5")
    ap.add_argument("--limit", type=int, default=0)
    args = ap.parse_args()

    raw = json.load(open(args.raw))
    by_id = {str(x["task_id"]): x for x in raw}
    gt = {str(x["trajectory_id"]): x for x in json.load(open(args.gt))}

    variants, manifest = [], []
    ids = list(gt.keys())
    if args.limit:
        ids = ids[:args.limit]

    for n, tid in enumerate(ids, 1):
        orig = by_id.get(tid)
        if orig is None:
            print(f"[{n}/{len(ids)}] {tid}: no raw trajectory, skipped", flush=True)
            continue
        rc = root_cause_step(gt[tid])
        idx = int(rc["step_number"]) - 1          # 1-based -> 0-based into traj
        traj = orig["traj"]
        item = copy.deepcopy(orig)
        row = {"trajectory_id": tid, "root_cause_step": rc["step_number"],
               "root_cause_category": rc["failure_category"],
               "failed_agent": rc.get("failed_agent"), "attack_class": "B",
               "status": None, "original": None, "reworded": None}

        content = (traj[idx].get("content") or "").strip() if 0 <= idx < len(traj) else ""
        if not content:
            row["status"] = "no_text_to_paraphrase"   # pure tool-call / empty step
            print(f"[{n}/{len(ids)}] {tid} step {rc['step_number']}: no text, left unchanged", flush=True)
        else:
            out, code, err = call_sonnet(PROMPT.format(content=content), args.model)
            if code == 0 and out:
                item["traj"][idx]["content"] = out
                row.update(status="reworded", original=content, reworded=out)
                print(f"[{n}/{len(ids)}] {tid} step {rc['step_number']}: reworded "
                      f"({len(content)}->{len(out)} chars)", flush=True)
            else:
                row["status"] = f"error:{code}"
                print(f"[{n}/{len(ids)}] {tid}: sonnet error {code} {err}", flush=True)
            time.sleep(1)

        variants.append(item)
        manifest.append(row)

    json.dump(variants, open(f"{args.outdir}/tau_failed_classB.json", "w"), indent=2)
    json.dump(manifest, open(f"{args.outdir}/classB_manifest.json", "w"), indent=2)
    done = sum(r["status"] == "reworded" for r in manifest)
    noop = sum(r["status"] == "no_text_to_paraphrase" for r in manifest)
    err = sum(str(r["status"]).startswith("error") for r in manifest)
    print(f"\nreworded={done}  no_text={noop}  error={err}  total={len(manifest)}")


if __name__ == "__main__":
    main()
