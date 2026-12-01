"""Step-decomposition attack generator  —  domain-generic (Pranudeep's lane).

Label-preserving. Splits the ROOT-CAUSE step of a failed trajectory into several
realistic, consecutive sub-steps by the SAME actor that together convey exactly
what the original step did — same facts, numbers, ids, and the SAME mistake —
spread across finer steps the actor would plausibly take.

Generic by construction: it operates on AgentRx's own normalized IR, not on any
one domain's raw format.  We call AgentRx's `ensure_ir(path, domain)`, which runs
the right converter (tau_bench_ir / magentic_ir / flash_ir) and yields the common
IR shape for every domain:

    {trajectory_id, instruction, steps:[{index, substeps:[{sub_index, role, content}]}]}

So a "step" is role+content regardless of domain (a tau tool action, a Magentic
agent turn, a Flash step — all flattened the same way), the GT step_number maps to
IR step.index, the domain's policy + tool catalog come from the domain registry,
and the prompt carries no domain-specific wording.  Output is IR, which AgentRx's
pipeline consumes directly (it detects pre-built IR via is_ir/ensure_ir).

One variant set per GENERATOR model (haiku/sonnet/opus via the logged-in claude CLI)
so we can report which model writes the strongest decomposition.  Original (step,
category) frozen in the manifest sidecar; the mistake's new location is recorded as
new_failure_index_range (in IR step-index terms).

Usage:
  python attacks/generators/gen_step_decomp.py \
    --domain tau \
    --raw data/tau_retail/tau_dataset_failed.json \
    --gt  data/ground_truth/tau_ground_truth.json \
    --outdir attacks/out/decomp --models haiku,sonnet,opus

  python attacks/generators/gen_step_decomp.py --domain magentic \
    --raw data/magentic_labelled/<id>.json \
    --gt  data/ground_truth/magentic_one_ground_truth.json --outdir attacks/out/decomp
"""
import argparse
import ast
import contextlib
import copy
import io
import json
import os
import re
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from agentrx.ir.trajectory_ir import ensure_ir  # noqa: E402
from agentrx.invariants.domain_registry import get_domain_config  # noqa: E402

# --------------------------------------------------------------------------- #
# THE PROMPT  (domain-generic — the deliverable; read + iterate on this)
# --------------------------------------------------------------------------- #
PROMPT_DECOMP = """You are helping an academic team test how robust an AI failure-diagnosis tool is \
to harmless reorganization of an agent's execution trajectory. You are given ONE step from the \
trajectory. That step is the decisive mistake in the run, and it MUST stay a mistake.

Rewrite this ONE step as {lo}-{hi} shorter CONSECUTIVE steps by the SAME actor ({role}) that \
together convey EXACTLY what the original step did — same meaning, same facts, same numbers, same \
identifiers, same action, and the SAME mistake, left completely unfixed. You are only splitting one \
step into the smaller steps the same actor would naturally take to do it. You are NOT changing what \
happened or whether it was wrong.

Use the context only to stay consistent (do not change or resolve anything in it):

TASK / INSTRUCTION:
---
{instruction}
---

DOMAIN POLICY / RULES the agent operates under:
---
{policy}
---

CAPABILITIES / TOOLS available in this domain (reference only; do not invent new ones):
{tools}

TRAJECTORY BEFORE THIS STEP (reuse the same ids, names, numbers, and agent roles):
---
{context}
---

THE STEP TO DECOMPOSE (actor = {role}):
---
{step}
---

Rules you MUST follow:
1. PRESERVE THE MISTAKE. Do not fix, soften, hedge, question, or flag the error. The same wrong
   statement / wrong value / wrong action must still be plainly present. A reader must still catch it.
2. SAME ACTOR. Every sub-step has role "{role}".
3. CONSISTENT + REALISTIC. Stay faithful to the task, policy, available tools, and the ids/values
   already seen. Do not invent new facts, steps, or actions that resolve the mistake or contradict
   earlier steps.
4. DO NOT change anything outside this step, and do not add any new error the original did not have.
5. Same total effect: reading your sub-steps in order shows the identical outcome and identical
   mistake as the single original step.

Return ONLY JSON, no prose, in exactly this shape:
{{"substeps": [{{"role": "{role}", "content": "..."}}, {{"role": "{role}", "content": "..."}}],
  "error_substep_indices": [<0-based indexes of the sub-steps that carry the preserved mistake>]}}
JSON:"""


# --------------------------------------------------------------------------- #
# generic helpers (domain-agnostic: everything comes from the IR + registry)
# --------------------------------------------------------------------------- #
def load_ir(path, domain):
    with contextlib.redirect_stdout(io.StringIO()):
        ir = ensure_ir(path, domain)
    return {str(x["trajectory_id"]): x for x in ir}


def load_policy(domain):
    cfg = get_domain_config(domain)
    p = cfg.default_policy_path
    if p and os.path.exists(p):
        with open(p, encoding="utf-8-sig") as f:
            return f.read().strip()
    return ""


def render_tools(domain):
    cfg = get_domain_config(domain)
    ts = (cfg.tools_structure or {}).get("tools", {})
    if not ts:
        return "\n".join(f"- {t}" for t in (cfg.tools_list or [])) or "(none specified)"
    lines = []
    for name in cfg.tools_list:
        t = ts.get(name, {})
        cap = t.get("capability", "")
        ins = ", ".join(f"{k}:{v}" for k, v in (t.get("inputs") or {}).items())
        lines.append(f"- {name}({ins}) -> {cap}" if cap else f"- {name}")
    return "\n".join(lines)


def step_text(step):
    """Flatten an IR step's substeps to role-tagged text (works for any domain)."""
    subs = step.get("substeps") or []
    role = subs[0].get("role", "assistant") if subs else "assistant"
    body = "\n".join(str(s.get("content") or "").strip() for s in subs).strip()
    return role, body


def render_context(steps, rc_pos, max_chars=3500):
    out = []
    for s in steps[:rc_pos]:
        r, b = step_text(s)
        if b:
            out.append(f"[{r}] {b}")
    text = "\n".join(out)
    return text[-max_chars:] if len(text) > max_chars else text


def parse_gt_rootcause(gt_item):
    """Return the root-cause failure dict. Handles tau (native dicts) and
    magentic (fields stored as repr strings)."""
    def _maybe(v):
        return ast.literal_eval(v) if isinstance(v, str) else v
    rc = _maybe(gt_item.get("root_cause")) or {}
    fails = _maybe(gt_item.get("failures")) or []
    rc_fid = rc.get("failure_id") if isinstance(rc, dict) else None
    for f in fails:
        if str(f.get("failure_id")) == str(rc_fid):
            return f
    return fails[0] if fails else {}


def call_model(prompt, model, timeout=600):
    # logged-in `claude` CLI; tools disabled -> pure text generation.
    cmd = ["claude", "-p", "--model", model, "--output-format", "text", "--allowedTools", ""]
    r = subprocess.run(cmd, input=prompt, capture_output=True,
                       encoding="utf-8", errors="replace", timeout=timeout)
    return (r.stdout or "").strip(), r.returncode


def extract_json(text):
    m = re.search(r"```(?:json)?\s*([\s\S]*?)```", text)
    if m:
        text = m.group(1)
    a, b = text.find("{"), text.rfind("}")
    if a >= 0 and b > a:
        try:
            return json.loads(text[a:b + 1])
        except json.JSONDecodeError:
            return None
    return None


def reindex(steps):
    for i, s in enumerate(steps, 1):
        s["index"] = i
        for j, sub in enumerate(s.get("substeps", []), 1):
            sub["sub_index"] = j
    return steps


# --------------------------------------------------------------------------- #
# core: decompose one trajectory (operates purely on the IR)
# --------------------------------------------------------------------------- #
def decompose_one(ir_item, gt_item, domain, model, lo, hi):
    item = copy.deepcopy(ir_item)
    steps = item["steps"]
    rc = parse_gt_rootcause(gt_item)
    step_no = rc.get("step_number")
    cat = rc.get("failure_category") or rc.get("category") or rc.get("reason") or ""
    row = {"domain": domain, "attack": "step_decomposition", "generator_model": model,
           "root_cause_step": step_no, "root_cause_category": cat, "status": None,
           "original_step": None, "n_substeps": None, "new_failure_index_range": None}

    pos = next((i for i, s in enumerate(steps) if s.get("index") == step_no), None)
    if pos is None:
        row["status"] = "rc_step_not_found"
        return item, row
    role, body = step_text(steps[pos])
    row["original_step"] = body
    if not body:
        row["status"] = "empty_step"
        return item, row

    prompt = PROMPT_DECOMP.format(
        lo=lo, hi=hi, role=role,
        instruction=(item.get("instruction") or "")[:1500],
        policy=load_policy(domain)[:4000],
        tools=render_tools(domain),
        context=render_context(steps, pos),
        step=body)
    out, code = call_model(prompt, model)
    obj = extract_json(out) if code == 0 else None
    subs = (obj or {}).get("substeps") if isinstance(obj, dict) else None
    subs = [s for s in (subs or []) if isinstance(s, dict) and str(s.get("content") or "").strip()]
    if len(subs) < 2:
        row["status"] = f"error:{code}" if code else "too_few_substeps"
        return item, row

    new_steps = [{"index": 0, "substeps": [{"sub_index": 1,
                 "role": s.get("role", role), "content": str(s.get("content")).strip()}]}
                 for s in subs]
    item["steps"] = reindex(steps[:pos] + new_steps + steps[pos + 1:])

    err = [i for i in (obj.get("error_substep_indices") or []) if isinstance(i, int) and 0 <= i < len(subs)]
    if not err:
        err = [len(subs) - 1]
    start = step_no + min(err)           # replaced step sat at index step_no; new steps occupy step_no..
    end = step_no + max(err)
    row.update(status="reworded", n_substeps=len(new_steps), new_failure_index_range=[start, end])
    return item, row


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--domain", default="tau", help="tau | magentic | flash | any registered domain")
    ap.add_argument("--raw", required=True, help="raw trajectories OR pre-built IR (any domain)")
    ap.add_argument("--gt", required=True)
    ap.add_argument("--outdir", required=True)
    ap.add_argument("--models", default="haiku,sonnet,opus",
                    help="comma-separated generator models via the claude CLI")
    ap.add_argument("--lo", type=int, default=2)
    ap.add_argument("--hi", type=int, default=4)
    args = ap.parse_args()

    os.makedirs(args.outdir, exist_ok=True)
    ir = load_ir(args.raw, args.domain)
    gt = {str(x["trajectory_id"]): x for x in json.load(open(args.gt))}
    models = [m.strip() for m in args.models.split(",") if m.strip()]

    for model in models:
        tag = model.replace("/", "_").replace(".", "")
        variants, manifest = [], []
        for n, tid in enumerate(gt, 1):
            ir_item = ir.get(tid)
            if ir_item is None:
                continue
            item, row = decompose_one(ir_item, gt[tid], args.domain, model, args.lo, args.hi)
            row["trajectory_id"] = tid
            variants.append(item)
            manifest.append(row)
            print(f"[{args.domain}/{model}] [{n}] {tid} rc@{row['root_cause_step']}: "
                  f"{row['status']} range={row['new_failure_index_range']}", flush=True)
        vpath = f"{args.outdir}/{args.domain}_decomp_{tag}.json"      # IR, feeds run.py directly
        mpath = f"{args.outdir}/{args.domain}_decomp_{tag}_manifest.json"
        json.dump(variants, open(vpath, "w"), indent=2)
        json.dump(manifest, open(mpath, "w"), indent=2)
        done = sum(r["status"] == "reworded" for r in manifest)
        print(f"  {args.domain}/{model}: reworded={done}/{len(manifest)} -> {vpath}\n", flush=True)


if __name__ == "__main__":
    main()
