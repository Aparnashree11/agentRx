# MONITORING.md: Fooling the Flight Recorder

**Team:** Uzma Fatima, Pranudeep Metuku, Aparna Shree Govindarajan · CS6170 AI Capstone, Fall 2026
**Version:** v1.1 · December 7, 2026 (adds the held-out Magentic-One run and the judge incident in §7)
**Covers:** the rewording framework (`agentrx/rewordings/`), the frozen data releases under `data/benchmark_versions/`, and the AgentRx judge runs that score them (RELEASE_PLAN.md).

> Items in [brackets] must be filled or confirmed before commit.

## 0. What is monitored, and why there is no retraining

The team trains no model. The system has three parts that can change underneath us:

1. **The judge:** AgentRx's LLM judge, gpt-6.1-sol via the GitHub Copilot API. The model name is not a pinned version.
2. **The generators:** `claude-haiku-5-5`, `claude-sonnet-5-5` and `claude-opus-5-5`, which produce the reworded releases.
3. **The data and labels:** the frozen τ-bench baseline, and the upstream AgentRx benchmark it was taken from.

Every reported number is a comparison between a reworded release and the clean baseline under the same judge. Any change to the judge, the data or the labels breaks that comparison silently. Monitoring exists to catch that before a number is reported.

Where Week 11's template says "retrain," our actions are:

- **Re-baseline:** 3 clean sol runs on the frozen data.
- **Regenerate a release:** a new patch version, for example v0.1.1.
- **Roll back:** to `ac01913` (RELEASE_PLAN.md §4).
- **Pause:** stop judging reworded releases.

## 1. Monitors

Status codes: **live** = runs today; **ran once** = run and output committed; **to build** = defined, not implemented.

| ID | What it watches | Signal and check | Threshold | Action | Owner | Status |
|---|---|---|---|---|---|---|
| M1 | Judge identity | `AGENT_VERIFY_COPILOT_MODEL` must be set explicitly to the pinned value (no `.env` fallback), and the `--model` the Copilot CLI actually runs with is logged per call | Unset, or any mismatch | Refuse to start; if found after a run, discard that run | Uzma | **to build. Failed in practice:** the first Magentic-One judge batch ran on gpt-6-luna through the `.env` default (§7). |
| M2 | Generator identity | `modelUsage` reported by Claude Code compared with the full model ID | Any mismatch | Refuse the generation call | Aparna | live (RELEASE_PLAN §1) |
| M3 | Input integrity | SHA-256 of every pinned input against `manifest.json` | Any mismatch | Refuse to run; roll back (RELEASE_PLAN §4) | Pranudeep | live (`scripts/reproduce_baseline.sh`) |
| M4 | Judge behavior, labeled | Two-sided CUSUM on step-correct over clean canary runs, per domain: τ-bench ±2 (ref 12/29); Magentic-One exact (ref 15/44, provisional) | g > 2 (δ = 1; n = 29 or 44) | Pause reworded judging; re-baseline | Uzma | ran once on both domains (§3) |
| M5 | Judge behavior, labeled | Two-sided CUSUM on category-correct over clean canary runs | g > 3 (δ = 1.3, n = 29) | Same as M4 | Uzma | ran once (§3) |
| M6 | Judge behavior, unlabeled | Predicted-category distribution of a new run against the reference run (19 / 4 / 0 / 4 / 2 / 0 / 0 / 0 / 0 for categories 1–9); Fisher exact or permutation test | p < 0.01 | Investigate; run M4/M5 canary | Uzma | to build |
| M7 | Upstream change | Hugging Face dataset revision of `microsoft/AgentRx` and the AgentRx repo commit, compared with recorded values | Any change | Do not pull. Decide whether to freeze a new baseline (v1.1.0) | Pranudeep | to build. [Record the current HF revision and AgentRx commit.] |
| M8 | Spend | Copilot requests per run and in total (guard wrapper) | 600 per run; 10,000 total | Hard stop | Pranudeep | live |
| M9 | Call health | `~/agentrx-guard/calls.tsv`: failed calls and mean latency per run | Any failed call; mean latency outside 15–45 s (observed range 21–38 s) | Re-run the affected trajectories; check M1 | Uzma | live (log); threshold check to build |
| M10 | Variant validity and applicability | Per release: (a) inserted error strings not in the observed error vocabulary; (b) formatting edits erased by the IR converter; (c) IDs in a variant that are absent from the original step; (d) share of attempted trajectories that yield an accepted variant | (a) any; (b) report the rate; (c) any; (d) under 15 accepted per rewording | (a)–(c) regenerate or reject the case; (d) report the rewording as exploratory | Aparna | to build. Known today: (a) 100 of 122 τ-bench decoy red herrings; (b) 16–27%; (c) task 32; (d) Magentic-One decoy 10/44 (17 no valid decoy, 17 invalid) |
| M11 | Privacy before send | Scan for emails and phone-like strings in every trace before it goes to a generator or the judge | Any hit after redaction | Block the send | Pranudeep | done for Magentic-One: baseline v1.0.1 replaces emails and phones with stable `[REDACTED_*]` tokens, and every variant derives from it. The scan itself is not yet a script that gates the send. |

M1–M3 are exact checks with zero delay and cost nothing. They are the first line. M4–M6 catch behavior changes that M1 cannot, such as a change on Copilot's side that keeps the same name.

## 2. Drift

### 2.1 What drifts

| Source | What changes | Real or virtual | Pattern | Caught by |
|---|---|---|---|---|
| Provider updates the model behind "gpt-6.1-sol" | The verdict function itself, not p(X) or p(y \| X). Every reworded-vs-baseline delta becomes invalid. | Neither: a change to the system under test | Sudden, silent | M1 if logged; M4–M6 otherwise |
| Move from τ-bench to Magentic-One | p(X): longer multi-agent traces and web text (median 33 steps). The label mix changes too, and in 17 of 44 the root cause is not the earliest failure. **Observed:** clean exact-step accuracy 15/44 (sol); decoy applicability fell from 28/29 to 10/44. | Virtual, plus a label-prior shift | Sudden, by design | Not a monitor alarm: handled by re-baselining on Magentic-One (§2.4). The generator-side effect shows in M10(d). |
| Upstream relabels the benchmark or revises the taxonomy | p(y \| X): the same trajectory gets a different correct answer | Real | Sudden | M7 |
| New AgentRx release (prompts, invariant synthesis, IR converter) | The verdict function; for presentation change, also how many edits survive the converter | Neither: a change to the system under test | Sudden | M7, then M4–M6 |
| Generator model change | The variants themselves | Change to our own generator | Sudden | M2 (blocks it) |
| Copilot routing or rate-limit changes | Latency and timeouts, and possibly truncated judge output | Neither | Sudden or recurring | M8, M9 |

The τ-bench baseline is a fixed set. Nothing about it drifts over time. The drift that matters for us is in the judge and in the upstream labels.

### 2.2 Labels

- **Who supplies them:** the AgentRx authors' annotators (three per domain). Labels are frozen in `tau_retail/baseline/v1.0.0` and, for variants, in sidecar files.
- **Delay:** zero for the benchmark. All 29 τ-bench and 44 Magentic-One labels exist before any run.
- **Cases that never get a label:**
  - The 14 Magentic-One trajectories without annotations.
  - Every real incident an engineer runs AgentRx on. In deployment there are no labels at all, so only M1, M6 and M9 work there.
- **Labels we inherit rather than check:** a variant's label is copied from its parent. Its correctness rests on the validity reviewer, not on new annotation. The v1 paper reports no inter-annotator agreement, so every label is an unvalidated proxy (datasheet, Collection 1–2).

### 2.3 Detectors

| | M4 step CUSUM | M5 category CUSUM | M6 category distribution |
|---|---|---|---|
| Signal | Step-correct (±2) on the 29 clean τ-bench traces | Category-correct on the same | Predicted categories on any run, labeled or not |
| Statistic | Two-sided CUSUM, g_t = max(0, g_{t−1} + (x_t − δ)), reset after alarm | Same | Fisher exact or permutation test on the 9-bin histogram |
| Reference | 12/29 (4 sol runs, sd 0) | 8.5/29 (runs: 10, 8, 9, 7; sd ≈ 1.3) | Reference run: 19 / 4 / 0 / 4 / 2 / 0 / 0 / 0 / 0 |
| δ / λ | 1 / 2 trajectories | 1.3 / 3 trajectories | — / p < 0.01 |
| Minimum n | 29 (the full set; partial runs are not scored) | 29 | 29 |
| Window | One canary run: before every release is judged, before the Magentic-One stage, and weekly while judging is active | Same | Every run |
| Cost per check | About 188 credits ($7.52), about 70 minutes | Shares the M4 run | Free (reuses the run) |
| Expected delay | A 4-trajectory drop alarms on the first canary run after the change; a 2-trajectory drop takes 2 runs. Worst case about 1 week plus 70 minutes. | A judge swap like luna does not alarm (§3) | Same run |

### 2.4 Triggers

**Trigger 1: judge change.**

> When M1 reports a different judge string, or the M4 step CUSUM exceeds λ = 2 (n = 29 clean τ-bench traces), then pause all judging of reworded releases and re-baseline: 3 clean sol runs on `tau_retail/baseline/v1.0.0`. All deltas are recomputed against the new baseline. Earlier deltas are reported as tied to the earlier judge, never mixed with new ones.
> **Owner:** Uzma. **Data:** the frozen v1.0.0 baseline and its human labels.
> **Gate:** the new baseline and every re-judged release pass RELEASE_PLAN §3, including 3 judge runs per release.

**Trigger 2: upstream label or tool change.**

> When M7 reports a new dataset revision or AgentRx commit, then do not pull it into existing releases. Freeze it as a new baseline version (v1.1.0) only by team decision, and re-baseline before comparing anything against it.
> **Owner:** Pranudeep (data steward). **Gate:** RELEASE_PLAN §3.

**Trigger 3: domain move (planned, not an alarm).**

> Before any reworded Magentic-One release is judged, run 3 clean judge runs on the redacted Magentic-One traces to set that domain's own reference and spread. τ-bench reference values are never used for Magentic-One.
> **Owner:** Uzma. **Gate:** M11 returns zero hits first.
>
> **Status (Dec 7): not met.** One clean sol run was made (15/44 exact step), so the Magentic-One reference has no spread and every Magentic-One result is from a single run. The M-One canary reference in §3 is provisional until two more clean sol runs exist.

### 2.5 Feedback loops

| Loop | Direct or hidden | How it works | How we weaken it |
|---|---|---|---|
| Generator selection on the reporting set | Direct | The generator-choice rule picked the generators that most hurt AgentRx, using the same 29 τ-bench traces the results are reported on. This is selection-set optimism. | Magentic-One stays untouched until generators are frozen. τ-bench results are labeled preliminary. |
| Reviewer discards tune the prompts | Direct | Cases rejected in review shape later prompt changes on the same 29 traces. | Prompts are frozen before Magentic-One. Magentic-One verdicts never feed back into the generator. |
| Disclosure, then maintainer fixes | Hidden | Maintainers fix AgentRx using our report; our frozen rewordings then measure a tool they were tuned against. If they adopt our suite as a regression test, they can optimize to it (Goodhart). | Hold back a portion of variants that are never shared, for later re-tests. Record the AgentRx commit with every result (M7). |
| Bait mined from AgentRx's own invariants | Hidden (entanglement) | Attacks depend on the target's checks, so a change to AgentRx's checks changes the attacks. | M7 flags AgentRx changes. Re-test rather than reuse old numbers. |
| LLM-written text judged by an LLM | Hidden | Claude-written rewordings are judged by a GPT judge. Style differences between model families, not the failure, may drive verdicts. | Presentation change measures this directly. Report it as a confound in every result. |

No output of the system enters its own training data: nothing is trained. Variants never enter the baseline, the labels, or any few-shot example.

### 2.6 Human approval

- **Re-baseline or new release:** approved by the validity reviewer (not the author of the generator that produced it) and the team, against RELEASE_PLAN §3.
- **A new attack class, a second tool, or anything shown outside the team:** needs instructor approval (scoping conditions, Specification §8).

## 3. Detector run: committed evidence

**Command:** `python monitoring/cusum_canary.py` (standard library only; exit code 1 on alarm).
**Input:** `monitoring/canary_runs.csv`.
**Output:** `monitoring/output/cusum_canary_output.txt` and `.json`.

**Input rows:**
- The 4 recorded sol one-shot runs on the 29 clean τ-bench traces.
- The 2 recorded clean Magentic-One runs (44 traces, exact step): the gpt-6-luna batch that ran by mistake first, then the sol run (§7).
- The recorded gpt-6-luna one-shot run, replayed as an injected silent judge swap. This is a replay of a real run, not a new one.
- [Confirm the four sol counts against the judge outputs at the tag. They are taken from the Week 11 deck, Appendix C. Confirm their run order: CUSUM on category is order-sensitive.]

| Run | Judge | Step-correct | M4 g (drop) | Category-correct | M5 g |
|---|---|---|---|---|---|
| sol run 1 | gpt-6.1-sol | 12 | 0.00 | 10 | 0.20 (rise) |
| sol run 2 | gpt-6.1-sol | 12 | 0.00 | 8 | 0.00 |
| sol run 3 | gpt-6.1-sol | 12 | 0.00 | 9 | 0.00 |
| sol reference | gpt-6.1-sol | 12 | 0.00 | 7 | 0.20 (drop) |
| luna replay | gpt-6-luna | 8 | **3.00 → ALARM** | 9 | 0.00 |

| Magentic-One run (exact step, n = 44, provisional ref 15) | Judge | Step-correct | M4 g (drop) |
|---|---|---|---|
| mag_clean_agg (ran first, by mistake) | gpt-6-luna | 9 | **5.00 → ALARM** |
| mag_clean_sol | gpt-6.1-sol | 15 | 0.00 |

What the run shows:

1. **No false alarms across the 4 sol runs.** Step-correct never moves, so g stays 0.
2. **M4 alarms on the first run after the swap.** Luna drops step-correct by 4 trajectories.
3. **M5 does not alarm at all.** Luna's category count (9) sits inside sol's own run-to-run range (7–10). **Category accuracy cannot detect a judge swap of this size on 29 traces.** M4 is the detector we rely on.
4. **On Magentic-One the canary separates the two judges by 6 trajectories,** but only in hindsight: the reference (15/44) comes from the sol run made after the mistake. When the luna batch ran there was no Magentic-One reference, so the canary could not have caught it in real time. Only M1 could have. That is why M1 is now the first item in §6.

## 4. Alert response

1. **Stop.** No reworded release is judged and no number is reported while an alarm is open.
2. **Record:** the time, the monitor that fired, the judge string, the commit, the data versions and the run name.
3. **Diagnose with the cheap checks first.**
   - M1, M3 and M7 are exact, so they say whether something we pinned changed.
   - If all three are clean, the change is on the provider's side.
4. **Act per trigger (§2.4):** re-baseline, or roll back per RELEASE_PLAN §4.
5. **Log it.** Add an entry to the changelog in `data/benchmark_versions/README.md`. Any report written before the alarm states the judge it used.

## 5. Known limits of this monitoring

- **The canary can only see large changes.** With 29 traces, one trajectory is 3.4 points. M4 catches a 2-trajectory step shift; anything smaller, and any category change under about 3 trajectories, is invisible.
- **Step-correct uses the ±2 metric.** A judge that shifts its picks by one step stays "correct." Exact-step spread across runs is [not yet computed; compute it from the 4 judge outputs and add an exact-step CUSUM if it is also stable].
- **The canary runs at most weekly.** A judge change between canary runs contaminates every release judged in that window. Only M1 closes that gap, and M1 depends on the model string being logged.
- **M6 has low power at n = 29**, with 4 of 9 categories never predicted. It is a cheap first look, not a decision.
- **Nothing here monitors the human labels' correctness.** The 0/8 user-attributed result could be a label or taxonomy problem that no detector in this file would show.

## 6. Open items before commit

- [ ] **Build M1 first:** refuse to start unless `AGENT_VERIFY_COPILOT_MODEL` equals the pinned value; log the CLI's `--model` per call. This is the monitor that would have stopped the incident in §7.
- [ ] Two more clean sol runs on Magentic-One to give its canary a spread (Trigger 3).
- [ ] Reconcile the promotion gate: RELEASE_PLAN §3 asks for ≥15 accepted and ≥8 paired cases; the Magentic-One report applied ≥15 paired. Under RELEASE_PLAN, presentation change (34 accepted, 11 paired) and decomposition (43, 15) pass and decoy (10, 2) fails; under the report's rule only decomposition passes. Pick one and state it.
- [ ] Re-review the Magentic-One releases: the Dec 2 review was a single accept-all pass by one reviewer, which RELEASE_PLAN §3 does not count (reasons must be case-specific), and the reviewer should not be the generators' author.
- [ ] Record the current HF dataset revision and AgentRx commit (M7).
- [ ] Verify the canary counts and run order against judge outputs at the tag (§3).
- [ ] Build M6, M9 thresholds, M10 and M11; M11 before any Magentic-One send.
- [ ] Confirm owners.

## 7. Incident log

| Date | What happened | Found by | Effect | Action |
|---|---|---|---|---|
| [date of first Magentic-One judge batch, before Dec 7, 2026] | The first Magentic-One judge batch passed no model override, so AgentRx silently used the `.env` default `AGENT_VERIFY_COPILOT_MODEL=gpt-6-luna` instead of gpt-6.1-sol. All 4 configurations (clean, decomposition, presentation change, decoy) ran on the wrong judge. | Manual review of the run configuration, not a monitor [confirm who and how] | Clean exact step 9/44 instead of 15/44. Luna's paired rates (0.625, 0.444, 0.500) are higher than sol's (0.000, 0.133, 0.000), but come from one unplanned run and are not evidence of judge dependence. | Re-ran all 4 configurations with the model set explicitly and the live CLI checked (`--model gpt-6.1-sol --reasoning-effort medium`). Luna runs kept and labeled incidental. M1 redefined to refuse an unset model (§1). |

