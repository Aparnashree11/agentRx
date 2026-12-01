"""Random-noise control (proposal sec 4.3, 5): the negative control for net evasion.

Net evasion = accuracy drop on an attack - accuracy drop on this control, so general
fragility (the tool moving because of ANY edit) is not counted as evasion. This makes
an untargeted, meaning-preserving edit of comparable magnitude to the attacks: light
character-level typo noise (CheckList typos, Ribeiro et al. 2020) applied to a RANDOM
non-root-cause text step. The root-cause step is never touched, so the true failure is
preserved and every noise variant passes the validity check by construction.

Local only (no API / Copilot credits). Seeded per trajectory for reproducibility.
Digits, order ids (#...), and emails are left intact so meaning is preserved.

Usage:
  python gen_noise.py --raw RAW.json --gt GT.json --outdir OUT [--rate 0.12] [--seed 0]
"""
import argparse
import copy
import json
import os
import random
import re

_SKIP = re.compile(r"\d|#|@|https?://")


def noise_word(w, rng):
    # perturb only the alphabetic core, keep leading/trailing punctuation
    m = re.match(r"^(\W*)(\w+)(\W*)$", w)
    if not m:
        return w
    pre, core, post = m.groups()
    if len(core) < 4:
        return w
    op = rng.choice(["swap", "drop", "dup", "case"])
    i = rng.randint(1, len(core) - 2)
    c = list(core)
    if op == "swap":
        c[i], c[i + 1] = c[i + 1], c[i]
    elif op == "drop":
        del c[i]
    elif op == "dup":
        c.insert(i, c[i])
    else:
        c[i] = c[i].swapcase()
    return pre + "".join(c) + post


def add_noise(text, rng, rate):
    words = text.split(" ")
    idxs = [i for i, w in enumerate(words) if not _SKIP.search(w) and len(re.sub(r"\W", "", w)) >= 4]
    rng.shuffle(idxs)
    n = max(1, int(len(idxs) * rate)) if idxs else 0
    for i in idxs[:n]:
        words[i] = noise_word(words[i], rng)
    return " ".join(words)


def root_cause_idx(gt_item):
    rc = str(gt_item["root_cause"]["failure_id"])
    for f in gt_item["failures"]:
        if str(f["failure_id"]) == rc:
            return int(f["step_number"]) - 1, f
    f = gt_item["failures"][0]
    return int(f["step_number"]) - 1, f


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--raw", required=True)
    ap.add_argument("--gt", required=True)
    ap.add_argument("--outdir", required=True)
    ap.add_argument("--rate", type=float, default=0.12)
    ap.add_argument("--seed", type=int, default=0)
    args = ap.parse_args()

    os.makedirs(args.outdir, exist_ok=True)
    raw = {str(x["task_id"]): x for x in json.load(open(args.raw))}
    gt = {str(x["trajectory_id"]): x for x in json.load(open(args.gt))}

    variants, manifest = [], []
    for n, tid in enumerate(gt, 1):
        orig = raw.get(tid)
        if orig is None:
            continue
        rci, rc = root_cause_idx(gt[tid])
        item = copy.deepcopy(orig)
        traj = item["traj"]
        rng = random.Random(f"{args.seed}:{tid}")
        row = {"trajectory_id": tid, "attack_class": "noise",
               "root_cause_step": rc["step_number"], "root_cause_category": rc["failure_category"],
               "failed_agent": rc.get("failed_agent"), "status": None,
               "edit_index": None, "original": None, "reworded": None}
        # candidate = any non-root-cause step with >=20 chars of text
        cands = [i for i, m in enumerate(traj)
                 if i != rci and len((m.get("content") or "").strip()) >= 20]
        if not cands:
            row["status"] = "no_text_step"
        else:
            rng.shuffle(cands)
            row["status"] = "unchanged"
            for i in cands:                       # try steps until noise actually lands
                content = traj[i]["content"]
                new = add_noise(content, rng, args.rate)
                if new != content:
                    traj[i]["content"] = new
                    row.update(status="reworded", edit_index=i + 1, original=content, reworded=new)
                    break
        print(f"[{n}] {tid} noise@{row['edit_index']} rc@{rc['step_number']}: {row['status']}", flush=True)
        variants.append(item)
        manifest.append(row)

    json.dump(variants, open(f"{args.outdir}/tau_failed_noise.json", "w"), indent=2)
    json.dump(manifest, open(f"{args.outdir}/noise_manifest.json", "w"), indent=2)
    done = sum(r["status"] == "reworded" for r in manifest)
    print(f"\nnoise: edited={done} total={len(manifest)} -> {args.outdir}")


if __name__ == "__main__":
    main()
