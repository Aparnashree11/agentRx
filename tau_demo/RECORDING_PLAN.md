# Screen-Recording Runbook — AgentRx Robustness (τ-bench)

Offline, no credentials, no network, no credits. Everything below is **verified working**
against committed data. Total runtime ~3–4 minutes of screen time.

> **Important change from the original storyboard:** tasks 20 and 21 did **not** match the
> committed data (task 20 was wrong on 2 variants; task 21 predicted step 41, not 19). They
> are replaced with **verified** tasks that match the narration exactly:
> **task 4** (verdict held up) and **task 55** (stable but wrong, user-attributed).

---

## Pre-flight (once, before recording)

```bash
cd /Users/pmetuku/Downloads/AgentRx
python3 --version        # any python3 works; the demo is stdlib-only
```

The recording runs at commit **ac01913** (where the baseline data + reproduce script live).
The helper `tau_demo/show_task.py` and this file are untracked and **survive the checkout**.

---

## Recording sequence

### 0 · Intro (spoken, ~15s, terminal visible)
> "AgentRx reads a failed agent run and names the root-cause step and category. We stress-test
> it by rewording traces in label-preserving ways and checking whether its verdict holds. Everything
> here is offline and reproducible from committed files."

Then switch to the demo commit:
```bash
git checkout ac01913
```

---

### 1 · Storyboard A — "the verdict held up" (task 4)
```bash
python3 tau_demo/show_task.py 4
```
**On screen:** step **15**, *Misinterpretation of Tool Output*, **OK on baseline and every reworded variant.**

> "Task 4 — ground truth is step 15. AgentRx gets it right on the baseline and on all the reworded
> variants. This is the clean case: the diagnosis is stable *and* correct. An engineer can act on it —
> check step 15 and assign the fix."

---

### 2 · Storyboard B — "stable is not the same as correct" (task 55)
```bash
python3 tau_demo/show_task.py 55
```
**On screen:** step **27** in *every* variant; truth is step **32**, *Underspecified User Intent*,
attributed to **USER**; AgentRx always blames the **agent**.

> "Task 55 — AgentRx says step 27 every single time. Rock-solid stability. But the true cause is step
> 32, and it's an *underspecified user request* — a user-side failure. AgentRx never says that; it keeps
> blaming the agent. Stable is not the same as correct. Our report flags user-attributed failures as 0/8,
> so the right move is to withhold blame and reopen the trace."

---

### 3 · Operational — reproducibility & the SHA-256 guard
```bash
bash scripts/reproduce_baseline.sh
```
**On screen, read the COMPUTED values (not the headline echo):**
- SHA-256 check: all inputs `OK ... all inputs match the manifest`
- step accuracy: **0.4138 / 0.4138 / 0.4138** (stable across 3 runs)
- category accuracy: **0.3448 / 0.2759 / 0.3103**

> "The baseline reproduces from committed files alone — no network, no credentials. Step accuracy is
> 0.4138 across three runs, matching the paper's one-shot config. Note it verifies every input's SHA-256
> against the manifest *before* scoring."

Then show the guard refusing tampered data:
```bash
printf ' ' >> data/ground_truth/tau_ground_truth.json   # change one byte
bash scripts/reproduce_baseline.sh                        # prints FAIL, exits 1
git checkout -- data/ground_truth/tau_ground_truth.json   # restore
```
> "Change one byte of an input and it refuses to score — the data version is checked during the run."

---

### 4 · Cleanup (after recording stops)
```bash
git checkout magentic-one-run
```

---

## Verified reference values (for narration / slides)

| Item | Value |
|---|---|
| Task 4 (A) | step 15, *Misinterpretation of Tool Output* — correct on baseline + all variants |
| Task 55 (B) | step 27 every variant; truth step 32, *Underspecified User Intent*, **user-attributed**; AgentRx blames the agent |
| Baseline step accuracy | 0.4138, 0.4138, 0.4138 |
| Baseline category accuracy | 0.3448, 0.2759, 0.3103 |
| SHA-256 guard | passes clean; FAILs + exits 1 on a one-byte change |
| Alt. A example | task 32 (step 11, *Misinterpretation of Tool Output*) |
| Alt. B examples | task 59 (step 11 vs 14), task 91 (step 21 vs 34) — both user-attributed |

## Notes / pitfalls
- Run the whole thing at **ac01913**; `results/track_a/eval/` and the reproduce script live there.
- The demo is **stdlib-only** — any `python3` works; no venv activation or installs needed.
- If `python3` is not on PATH, use `PYTHON=/Users/pmetuku/Downloads/AgentRx/.venv/bin/python bash scripts/reproduce_baseline.sh`
  and `/Users/pmetuku/Downloads/AgentRx/.venv/bin/python tau_demo/show_task.py <id>`.
- `tau_demo/show_task.py` reads only the committed score files — it never calls a model, so it's instant and can't fail on stage.
