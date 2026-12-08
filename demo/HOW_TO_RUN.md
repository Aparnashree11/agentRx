# AgentRx Rewording Demo — How to Run

A one-page local web app for the presentation. It runs **AgentRx live** on the
`gpt-6.1-sol` judge in **two phases** on the **Analyze** tab:
- **Phase A — Generate rewordings:** apply the three label-preserving rewordings
  (step-decomposition, presentation-change, step-decoy) and show each for review.
- **Phase B — Run AgentRx:** judge the clean trace + each rewording, showing
  **HELD** (robust) or **FOOLED** (moved off the root) per rewording.

No installs needed — the backend uses only the Python standard library and the
project's existing `.venv`. It is **live**, so it spends Copilot credits (see §4).

---

## ▶ Demo run — the exact steps (follow top to bottom)

> Do the one-time checks in **§0** once before recording. Then perform these steps in order.
> Cost ≈ **15 Copilot premium requests (~$0.60–$0.80)**; requires Copilot credits (see §4).

**1. Start the app** — open a terminal and run:
```bash
cd /Users/pmetuku/Downloads/AgentRx
git checkout magentic-one-run
.venv/bin/python demo/serve.py
```
Wait until it prints: `AgentRx demo running ->  http://127.0.0.1:8750`. Leave this terminal running.

**2. Open the page** — in a browser go to **http://127.0.0.1:8750**, then click **Analyze** in the left sidebar.

**3. Upload the trajectory** — click the upload area (or drag the file in) and choose:
```
data/benchmark_versions/magentic_one/baseline/v1.0.1/trajectories/b816bfce-3d80-4913-a07d-69b752ce6377.json
```
Confirm the status reads **"labeled — full flow."**

**4. Phase A — click “▶ Generate rewordings.”** Wait ~1–2 min.
Three review cards appear: **step-decomposition** and **presentation-change** are rewritten;
**step-decoy** shows **"no valid reword"** (expected for this trajectory). *(This is Storyboard A — show the rewordings.)*

**5. Phase B — click “▶ Run AgentRx on these rewordings.”** Wait a few minutes.
Read the verdicts:
- Baseline → **step 17** (correct)
- **Step decomposition → FOOLED** (AgentRx drifts to step 18)
- **Presentation change → HELD**

*(This is Storyboard B — AgentRx run against the rewordings. The judge is stochastic, so the
decomposition "FOOLED" is likely but not guaranteed on a single run.)*

**6. (Optional) Export** — click **Export JSON** to save the report (also kept under the **Runs** tab).

**7. Stop** — in the terminal press **Ctrl-C**.

---

## 0 · Prerequisites (one-time check)

Run these from the repo root (`AgentRx/`):

```bash
# 1. You are in the repo root and on the branch that has the data
git rev-parse --show-toplevel          # should print .../AgentRx
git branch --show-current              # should be: magentic-one-run

# 2. The virtualenv exists
ls .venv/bin/python

# 3. The redacted baseline data is present (the demo needs it)
ls data/benchmark_versions/magentic_one/baseline/v1.0.1/trajectories | head
ls data/benchmark_versions/magentic_one/baseline/v1.0.1/magentic_one_ground_truth.json

# 4. GitHub Copilot CLI is installed and logged in (the live judge uses it)
copilot --version
#   If it is not authenticated, run `copilot` once and sign in before the demo.
```

> The demo always uses **`gpt-6.1-sol`** — the server sets that automatically, so you
> do **not** need to touch `.env` (whose default is `gpt-6-luna`).

---

## 1 · Start the server

From the repo root:

```bash
.venv/bin/python demo/serve.py
```

You will see:

```
  AgentRx demo running ->  http://127.0.0.1:8750
  (judge: gpt-6.1-sol, live)  Ctrl-C to stop
```

Leave this terminal running.

**Use a different port** (if 8750 is taken):

```bash
DEMO_PORT=8760 .venv/bin/python demo/serve.py
```

---

## 2 · Open the page

In a browser:

```
http://127.0.0.1:8750
```

(or the port you chose)

---

## 3 · Drive the two-phase flow (on the **Analyze** tab)

The UI runs in two visible phases, matching the storyboard (A = rewordings, B = AgentRx).

**Step 1 — Upload a trajectory.**
Drop a `.json` trajectory file onto the upload area (or click to browse). A JSON list of
events, or `{"events":[…]}`. If it's a known labeled trajectory it's recognized
automatically ("labeled — full flow"); an unlabeled file runs baseline only.
Recommended file for the demo:
```
data/benchmark_versions/magentic_one/baseline/v1.0.1/trajectories/b816bfce-3d80-4913-a07d-69b752ce6377.json
```

**Phase A — click “▶ Generate rewordings”.**
Generates the three label-preserving rewordings and shows a **review card** for each:
what changed, step count before→after, the model's decision, and its rationale. No judging
happens yet. (≈3 Copilot calls; ~1–2 min.) Review these on camera — this is Storyboard A.
> For `b816bfce`, step-decoy shows **"no valid reword"** (none exists for it) — expected;
> decomposition and presentation are generated.

**Phase B — click “▶ Run AgentRx on these rewordings”.**
Runs AgentRx (`gpt-6.1-sol`) on the clean trace and each reworded release, then compares.
Each card shows **HELD** (AgentRx kept the true root) or **FOOLED** (it moved off it), plus
the baseline verdict and an overall `N held · M fooled` badge. (≈9–12 Copilot calls; a few
minutes.) This is Storyboard B. Use **Export JSON** to save the report; it's also kept under
the **Runs** tab.

> Expected for `b816bfce` on sol: baseline → step 17 (correct); **step-decomposition → FOOLED**
> (drifts to step 18); presentation → HELD. Note the judge is stochastic, so the fooling is
> likely but not guaranteed on any single run.

---

## 4 · Credits (this demo is live — it spends Copilot premium requests)

- A full two-phase run ≈ **15 Copilot premium requests** (~**$0.60–$0.80** at ~$0.04/request;
  more if model multipliers apply). Budget one dress run + one real take.
- If you see **"exceeded your monthly quota"**, you're out of credits — top up / raise the
  spending limit in GitHub Copilot billing. The server pins the judge to `gpt-6.1-sol`.
- Zero-credit alternative (offline τ-bench demo): see `tau_demo/RECORDING_PLAN.md`.

---

## 5 · Stop the server

In the server terminal, press **Ctrl-C**.

---

## Trajectory upload format

A trajectory file is JSON — either a bare list of event objects, or `{"events": [ ... ]}`.
Each event looks like `{"role": "...", "content": "..."}`.

- Uploaded files **without** a ground-truth label run **baseline localization only**
  (the three rewordings target the labeled root cause, so they need a known root).
- To show the full rewording story on an upload, use one of the 44 labeled
  Magentic-One trajectories.

---

## Troubleshooting

| Symptom | Fix |
|---|---|
| `missing .venv python` / `missing baseline trajectories` on startup | You are not on `magentic-one-run` or not in the repo root. `git checkout magentic-one-run`, `cd` to repo root. |
| Browser can't connect | Server not running, or wrong port. Restart step 1; match the port in the URL. |
| Live run errors or hangs | Check Copilot is logged in (`copilot --version`), check the log panel, and retry. One rewording failing no longer aborts the others. |
| `exceeded your monthly quota` in the log | Out of Copilot credits — top up / raise the spending limit in GitHub Copilot billing, then retry. Or record the offline demo (`tau_demo/RECORDING_PLAN.md`). |
| "This review session expired" on Phase B | The server restarted between Phase A and B. Re-run **Generate rewordings**, then Phase B. |
| “No valid reword” on a card | That trajectory admits no valid label-preserving version for that method (expected for some; step-decoy especially). |
| Port already in use | Start with `DEMO_PORT=8760 …` and open that port. |

---

## What the pipeline does per run (for reference)

```
baseline:   run.py <trajectory> --domain magentic --ground-truth <gt> --dynamic-mode oneshot
per reword: python -m agentrx.rewordings.<variant> generate ...   (Copilot generator)
            python -m agentrx.rewordings.<variant> release  ...   (auto-accept, demo only)
            run.py <reworded> ...                                 (AgentRx judge, sol)
            python -m agentrx.rewordings.<variant> compare  ...   (HELD / FOOLED)
```

Judge model is pinned to `gpt-6.1-sol` for every call. Temporary run files live under
`demo/_work/` and are cleaned up automatically.
