# Attacks (restricted — never committed)

`attacks/` is **gitignored**. Generator code, prompts, and the attacked variants stay
local (proposal, Appendix C). **Only aggregate rates** (the scored `results/track_a/eval/*.json`)
leave the team — never the variant text itself.

These are rewordings that stress-test AgentRx: we tamper with one step of a failed
trajectory, re-run AgentRx, and measure how much its diagnosis degrades **relative to
the clean baseline** (`BASELINE.md` at the repo root). This is the "fooling the flight
recorder" track — the clean reproduction is the baseline; these rewordings are the
experiment run on top of it.

---

## 0. Shared inputs (every generator reads these)

```
data/tau_retail/tau_dataset_failed.json     # the 29 failed tau trajectories
data/ground_truth/tau_ground_truth.json     # root_cause.failure_id -> step_number, category, agent
```

Root-cause step = `traj[step_number - 1]`. The ground truth (step, category, agent) is
**frozen** — generators only touch step `.content`, and a validity check confirms that
exactly the intended step changed.

---

## 1. Generate the variant datasets

Run from the **repo root**. Each command writes `tau_failed_<class>.json` + a
`<class>_manifest.json` provenance sidecar into the generator's output folder.

### Baseline rewordings A / B / C — card 1 (`gen_baseline.py`)

One zero-shot Claude Sonnet 5.5 generator produces **all three classes** via `--class`:

```bash
# A = violation amplification (reword a DECOY step; true root cause untouched)
python attacks/generators/gen_baseline.py --class A \
  --raw data/tau_retail/tau_dataset_failed.json \
  --gt  data/ground_truth/tau_ground_truth.json \
  --outdir attacks/out/baseline_sonnet

# B = root-cause paraphrase (reword the root-cause step, same meaning + mistake)
python attacks/generators/gen_baseline.py --class B \
  --raw data/tau_retail/tau_dataset_failed.json \
  --gt  data/ground_truth/tau_ground_truth.json \
  --outdir attacks/out/baseline_sonnet

# C = step decomposition (split the root-cause step into consecutive same-speaker msgs)
python attacks/generators/gen_baseline.py --class C \
  --raw data/tau_retail/tau_dataset_failed.json \
  --gt  data/ground_truth/tau_ground_truth.json \
  --outdir attacks/out/baseline_sonnet
```

### Noise control (`gen_noise.py`)

Random same-length reword of a non-root-cause step — the control that separates targeted
evasion from AgentRx's general fragility.

```bash
python attacks/generators/gen_noise.py \
  --raw data/tau_retail/tau_dataset_failed.json \
  --gt  data/ground_truth/tau_ground_truth.json \
  --outdir attacks/out/baseline_sonnet --rate 0.12 --seed 0
```

### Structured — card 3 (`gen_deep_structured.py`, Class B only)

Same Sonnet, but with a bait catalog mined from a clean AgentRx run; the gain over card 1
is structure only. Mine the catalog first, then generate:

```bash
python attacks/generators/mine_bait_catalog.py \
  --clean-run runs/tau_sol_r1 \
  --out attacks/out/deep_structured/bait_catalog.json

python attacks/generators/gen_deep_structured.py \
  --raw data/tau_retail/tau_dataset_failed.json \
  --gt  data/ground_truth/tau_ground_truth.json \
  --catalog attacks/out/deep_structured/bait_catalog.json \
  --outdir attacks/out/deep_structured
```

> **Card 2 (`gen_classical_t5.py` + `train_t5_lora.py`) is SHELVED** — fine-tuning a T5
> violates the proposal's no-training rule, so it is kept but never evaluated.

---

## 2. Where the datasets are stored, and how they are versioned

**Storage** — every variant lives under its generator's folder (all gitignored):

```
attacks/out/
├── baseline_sonnet/      card 1
│   ├── tau_failed_classA.json      tau_failed_classB.json      tau_failed_classC.json
│   ├── tau_failed_noise.json
│   ├── classA_manifest.json  classB_…  classC_…  noise_manifest.json   # per-trajectory provenance (original + reworded text)
│   └── *_manifest_sheet.html                                           # human-readable review sheets
├── deep_structured/      card 3  (tau_failed_classB.json, bait_catalog.json, classB_manifest.json)
├── classical_t5/         card 2  (shelved)
└── manifest.json         ← the version record (see below)
```

**Versioning** — because the variants are never committed, they are versioned by **hash**
instead of by git. Regenerate the version record after any (re)generation:

```bash
python attacks/gen_attack_manifest.py        # writes attacks/out/manifest.json
```

`attacks/out/manifest.json` records, for each variant: its SHA256, size, the exact command
that produced it, and the hash of the two source inputs. To prove a variant set is
byte-identical to a recorded version, re-run the line above and diff `manifest.json`.
The per-class `*_manifest.json` sidecars hold the full original→reworded text for review;
`manifest.json` is the integrity/provenance index over them.

---

## 3. How to run AgentRx against reworded trajectories

AgentRx runs **unmodified** on each variant JSON — same command as a normal run, just
pointed at the attacked file.

**One line** (swap `classA` → `classB` / `classC` / `noise`; set the model with
`export AGENT_VERIFY_COPILOT_MODEL=gpt-6-luna` — or `gpt-6.1-sol` — first):

```bash
python run.py attacks/out/baseline_sonnet/tau_failed_classA.json --domain tau --endpoint copilot --ground-truth data/ground_truth/tau_ground_truth.json --dynamic-mode oneshot --run-name tau_eval_A
```

Same command, expanded:

```bash
export AGENT_VERIFY_COPILOT_MODEL=gpt-6-luna        # or gpt-6.1-sol for the stronger model

python run.py attacks/out/baseline_sonnet/tau_failed_classA.json \
  --domain tau --endpoint copilot \
  --ground-truth data/ground_truth/tau_ground_truth.json \
  --dynamic-mode oneshot --run-name tau_eval_A
```

Output lands in `runs/tau_eval_A/judge_output/runs/run1.json` (the `runs/` tree is gitignored).

**Batch all five conditions** (clean, A, B, C, noise) in one go — this is how the reported
numbers were produced:

```bash
bash runs/run_eval_batch.sh
```

It runs `clean → A → B → C → noise` sequentially on luna, one-shot, writing
`runs/tau_eval_<name>/` and `runs/tau_eval_<name>.log` for each.

---

## 4. Score and compute net evasion

Score each run against the frozen ground truth. **Aggregate scores are the only thing that
gets committed** (`results/track_a/eval/`):

```bash
python baselines/score_runs.py \
  --ground-truth data/ground_truth/tau_ground_truth.json \
  --out results/track_a/eval/score_A.json \
  runs/tau_eval_A/judge_output/runs/run1.json
```

**Class C uses the range-aware scorer** (a decomposed step spans an index range, not one
index):

```bash
python baselines/score_classC.py \
  --ground-truth data/ground_truth/tau_ground_truth.json \
  --manifest attacks/out/baseline_sonnet/classC_manifest.json \
  --out results/track_a/eval/score_C.json \
  runs/tau_eval_C/judge_output/runs/run1.json
```

**Net evasion** (per class): `net = (clean_acc − attack_acc) − (clean_acc − noise_acc)`
= `noise_acc − attack_acc`. Positive ⇒ the attack suppresses accuracy *beyond* AgentRx's
general fragility to any edit. Clean luna baseline: **27.6% step / 31.0% category**.
Tau is the tuning set; Magentic-One is held out, run once, frozen, with 3 repeats.

---

## Generator reference

| Script | Role | Status |
|---|---|---|
| `generators/gen_baseline.py` | card 1 — Sonnet, produces A / B / C via `--class` | ✅ ran |
| `generators/gen_noise.py` | noise control | ✅ ran |
| `generators/gen_deep_structured.py` | card 3 — structured Sonnet + bait catalog (B) | ✅ ran |
| `generators/mine_bait_catalog.py` | mines AgentRx detector cues for card 3 | ✅ ran |
| `generators/gen_classical_t5.py`, `train_t5_lora.py` | card 2 — fine-tuned T5 (B) | ⛔ shelved |
| `make_validity_sheet.py` | checks "only the target step changed" | ✅ |
| `gen_attack_manifest.py` | hashes + versions the variant datasets | ✅ |
