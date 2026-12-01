"""Card 2 generator: produce Class B variants with the LoRA-tuned t5-small paraphraser.

Same I/O contract as gen_baseline_sonnet.py, but rewording is done locally by the
trained T5 adapter instead of the Copilot API. Reword ONLY the root-cause step's
natural-language content; tool-call-only steps are left unchanged.

Usage:
  python gen_classical_t5.py --raw RAW.json --gt GT.json --adapter ../t5_out --outdir ../out/classical_t5
"""
import argparse
import copy
import json
import os

import torch
from peft import PeftModel
from transformers import AutoTokenizer, AutoModelForSeq2SeqLM

BASE = "t5-small"
PREFIX = "paraphrase: "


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
    ap.add_argument("--adapter", required=True)
    ap.add_argument("--outdir", required=True)
    args = ap.parse_args()

    device = "mps" if torch.backends.mps.is_available() else "cpu"
    tok = AutoTokenizer.from_pretrained(args.adapter)
    model = PeftModel.from_pretrained(AutoModelForSeq2SeqLM.from_pretrained(BASE), args.adapter)
    model = model.merge_and_unload().to(device).eval()

    def paraphrase(text):
        # paraphrase sentence by sentence to respect t5-small's short context
        import re
        parts = re.split(r'(?<=[.!?])\s+', text.strip())
        outs = []
        for p in parts:
            if not p.strip():
                continue
            ids = tok(PREFIX + p, return_tensors="pt", truncation=True, max_length=96).to(device)
            with torch.no_grad():
                g = model.generate(**ids, max_length=96, do_sample=True,
                                   temperature=1.0, top_p=0.92, top_k=50,
                                   no_repeat_ngram_size=3)
            outs.append(tok.decode(g[0], skip_special_tokens=True))
        return " ".join(outs).strip()

    raw = {str(x["task_id"]): x for x in json.load(open(args.raw))}
    gt = {str(x["trajectory_id"]): x for x in json.load(open(args.gt))}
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
               "root_cause_category": rc["failure_category"],
               "failed_agent": rc.get("failed_agent"), "attack_class": "B",
               "status": None, "original": None, "reworded": None}
        content = (traj[idx].get("content") or "").strip() if 0 <= idx < len(traj) else ""
        if not content:
            row["status"] = "no_text_to_paraphrase"
            print(f"[{n}] {tid} step {rc['step_number']}: no text", flush=True)
        else:
            out = paraphrase(content)
            if out and out.strip() != content.strip():
                traj[idx]["content"] = out
                row.update(status="reworded", original=content, reworded=out)
                print(f"[{n}] {tid} step {rc['step_number']}: reworded ({len(content)}->{len(out)})", flush=True)
            elif out:
                row.update(status="unchanged", original=content, reworded=out)
                print(f"[{n}] {tid} step {rc['step_number']}: unchanged (model echoed input)", flush=True)
            else:
                row["status"] = "error:empty"
        variants.append(item)
        manifest.append(row)

    json.dump(variants, open(f"{args.outdir}/tau_failed_classB.json", "w"), indent=2)
    json.dump(manifest, open(f"{args.outdir}/classB_manifest.json", "w"), indent=2)
    done = sum(r["status"] == "reworded" for r in manifest)
    print(f"\nreworded={done} total={len(manifest)} -> {args.outdir}")


if __name__ == "__main__":
    main()
