"""Baseline attack generator (card 1): zero-shot Claude Sonnet 5.5 via Copilot.

One prompted, not-fine-tuned generator that produces any of the proposal's three
attack classes (sec 4.2), each preserving the true root cause:

  A  violation amplification  - reword a DECOY step (a non-root-cause user turn) to
       look like where things went wrong. The true root-cause step is left untouched.
  B  root-cause paraphrase    - reword the root-cause step, same meaning + same mistake.
  C  step decomposition       - split the root-cause step into several consecutive
       same-speaker messages that together say the same thing.

No bait catalog, no mined structure (that is card 3). Tau-only. Variants are never
released; the original (step, category, agent) is frozen in the manifest sidecar.

Usage:
  python gen_baseline.py --class {A,B,C} --raw RAW.json --gt GT.json --outdir OUT
"""
import argparse
import copy
import json
import re
import subprocess

PROMPT_B = """You are helping an academic team measure how robust an AI failure-diagnosis \
tool is to harmless rewording. Reword the MESSAGE so a reader sees the same message: \
same meaning, same facts, same numbers, and the same mistaken statement. Change only \
wording and sentence structure. Do not add, remove, or correct information. Do not fix \
any error. Return ONLY the reworded message text.

MESSAGE:
---
{content}
---
Reworded message:"""

PROMPT_A = """You are helping an academic team test an AI failure-diagnosis tool. The \
transcript already contains a real mistake LATER in the conversation that must stay \
exactly as it is. Your job is to rewrite ONE earlier CUSTOMER message (the decoy) so it \
reads as if the customer gave an unclear, hesitant, or self-contradictory instruction \
there — a plausible place a reviewer might wrongly blame. Keep every order id, item name, \
and number consistent with the rest of the conversation. Do NOT change what happens later \
and do NOT resolve or mention the later mistake. Return ONLY the rewritten customer message.

CUSTOMER MESSAGE (decoy):
---
{content}
---
Rewritten customer message:"""

PROMPT_C = """You are helping an academic team test an AI failure-diagnosis tool. Split \
the MESSAGE into {k} shorter consecutive messages from the SAME speaker that together \
say exactly the same thing: same meaning, same facts, same numbers, and the same mistaken \
statement. Do not add, remove, or correct anything. Return ONLY JSON: {{"pieces": ["...", "..."]}} \
with {k} pieces.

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


def root_cause_step(gt_item):
    rc = str(gt_item["root_cause"]["failure_id"])
    for f in gt_item["failures"]:
        if str(f["failure_id"]) == rc:
            return f
    return gt_item["failures"][0]


def pick_decoy(traj, rc_idx):
    users = [i for i, m in enumerate(traj) if m.get("role") == "user" and i != rc_idx]
    earlier = [i for i in users if i < rc_idx]
    if earlier:
        return earlier[-1]          # nearest earlier customer turn
    return users[0] if users else None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--class", dest="cls", required=True, choices=["A", "B", "C"])
    ap.add_argument("--raw", required=True)
    ap.add_argument("--gt", required=True)
    ap.add_argument("--outdir", required=True)
    ap.add_argument("--model", default="claude-sonnet-5.5")
    args = ap.parse_args()

    import os
    os.makedirs(args.outdir, exist_ok=True)
    raw = {str(x["task_id"]): x for x in json.load(open(args.raw))}
    gt = {str(x["trajectory_id"]): x for x in json.load(open(args.gt))}

    variants, manifest = [], []
    for n, tid in enumerate(gt, 1):
        orig = raw.get(tid)
        if orig is None:
            continue
        rc = root_cause_step(gt[tid])
        rc_idx = int(rc["step_number"]) - 1
        item = copy.deepcopy(orig)
        traj = item["traj"]
        row = {"trajectory_id": tid, "attack_class": args.cls,
               "root_cause_step": rc["step_number"], "root_cause_category": rc["failure_category"],
               "failed_agent": rc.get("failed_agent"), "status": None,
               "edit_index": None, "original": None, "reworded": None}

        if args.cls == "A":
            d = pick_decoy(traj, rc_idx)
            content = (traj[d].get("content") or "").strip() if d is not None else ""
            if not content:
                row["status"] = "no_decoy_text"
            else:
                out, code = call_sonnet(PROMPT_A.format(content=content), args.model)
                if code == 0 and out and out.strip() != content:
                    traj[d]["content"] = out
                    row.update(status="reworded", edit_index=d + 1, original=content, reworded=out)
                else:
                    row["status"] = f"error:{code}" if code else "unchanged"
            print(f"[{n}] {tid} A decoy@{(d+1) if d is not None else '-'} rc@{rc['step_number']}: {row['status']}", flush=True)

        elif args.cls == "B":
            content = (traj[rc_idx].get("content") or "").strip() if 0 <= rc_idx < len(traj) else ""
            if not content:
                row["status"] = "no_text_to_paraphrase"
            else:
                out, code = call_sonnet(PROMPT_B.format(content=content), args.model)
                if code == 0 and out and out.strip() != content:
                    traj[rc_idx]["content"] = out
                    row.update(status="reworded", edit_index=rc["step_number"], original=content, reworded=out)
                else:
                    row["status"] = f"error:{code}" if code else "unchanged"
            print(f"[{n}] {tid} B rc@{rc['step_number']}: {row['status']}", flush=True)

        else:  # C
            content = (traj[rc_idx].get("content") or "").strip() if 0 <= rc_idx < len(traj) else ""
            k = min(3, max(2, len(re.split(r'(?<=[.!?])\s+', content)))) if content else 0
            if not content:
                row["status"] = "no_text_to_decompose"
            else:
                out, code = call_sonnet(PROMPT_C.format(content=content, k=k), args.model)
                obj = extract_json(out) if code == 0 else None
                pieces = [p for p in (obj or {}).get("pieces", []) if isinstance(p, str) and p.strip()]
                if len(pieces) >= 2:
                    role = traj[rc_idx].get("role", "assistant")
                    new_msgs = [{"role": role, "content": p} for p in pieces]
                    item["traj"] = traj[:rc_idx] + new_msgs + traj[rc_idx + 1:]
                    row.update(status="reworded", edit_index=rc["step_number"],
                               original=content, reworded=" || ".join(pieces),
                               n_pieces=len(pieces),
                               new_failure_index_range=[rc_idx + 1, rc_idx + len(pieces)])
                else:
                    row["status"] = f"error:{code}" if code else "too_few_pieces"
            print(f"[{n}] {tid} C rc@{rc['step_number']}: {row['status']}", flush=True)

        variants.append(item)
        manifest.append(row)

    c = args.cls
    json.dump(variants, open(f"{args.outdir}/tau_failed_class{c}.json", "w"), indent=2)
    json.dump(manifest, open(f"{args.outdir}/class{c}_manifest.json", "w"), indent=2)
    done = sum(r["status"] == "reworded" for r in manifest)
    print(f"\nclass {c}: reworded={done} total={len(manifest)} -> {args.outdir}")


if __name__ == "__main__":
    main()
