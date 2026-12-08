#!/usr/bin/env python3
"""
AgentRx rewording-robustness demo server (stdlib only -- no pip installs).

What it does:
  * Serves a clean one-page UI (index.html) explaining AgentRx and the experiment.
  * Lets you upload a trajectory (.json). Uploads that match one of the labeled
    baseline trajectories are recognized and get the full rewording analysis.
  * On "Run AgentRx" it runs the FULL pipeline LIVE on the gpt-6.1-sol judge:
       baseline judge -> (generate + release + judge + compare) x 3 rewordings
    streaming progress to the browser.
  * "Show last good run" instantly returns the cached real result (safety net).

Run it:   .venv/bin/python demo/serve.py        (then open http://127.0.0.1:8750)
Stop it:  Ctrl-C
"""
import json, os, sys, time, uuid, shutil, hashlib, subprocess, threading, traceback
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

DEMO   = Path(__file__).resolve().parent
REPO   = DEMO.parent
PY     = str(REPO / ".venv/bin/python")
BASE   = REPO / "data/benchmark_versions/magentic_one/baseline/v1.0.1"
TRAJ   = BASE / "trajectories"
GT     = BASE / "magentic_one_ground_truth.json"
CACHE  = DEMO / "cache"
WORK   = DEMO / "_work"
UPLOADS= DEMO / "_uploads"
RUNS   = DEMO / "_runs"
PORT   = int(os.environ.get("DEMO_PORT", "8750"))

VARIANTS = ["step_decomposition", "presentation_change", "step_decoy"]
PRETTY   = {"step_decomposition": "Step decomposition",
            "presentation_change": "Presentation change",
            "step_decoy": "Step decoy"}
GEN_MODEL= {"step_decomposition": "claude-haiku-5.5",
            "presentation_change": "claude-opus-5.5",
            "step_decoy": "claude-sonnet-5.5"}
# presentation_change on magentic has no default prose roles -> must pass them explicitly.
# Locked choice: the six Orchestrator role strings only (byte-identical elsewhere).
PROSE_ROLES = ["Orchestrator (-> Assistant)", "Orchestrator (-> ComputerTerminal)",
               "Orchestrator (-> FileSurfer)", "Orchestrator (-> WebSurfer)",
               "Orchestrator (termination condition)", "Orchestrator (thought)"]
GOOD = {"found_error_substep", "same_step_same_category", "same_original_event"}
BAD  = {"drifted_within_decomposition", "other_original_event", "invalid_variant_step",
        "category_changed", "step_moved", "inserted_decoy"}

def ENV():
    e = dict(os.environ)
    e["AGENT_VERIFY_COPILOT_MODEL"] = "gpt-6.1-sol"   # pin the primary judge
    e["AGENT_VERIFY_ENDPOINT_TYPE"] = "copilot"
    return e

def verdict(outcome):
    return "held" if outcome in GOOD else ("fooled" if outcome in BAD else "excluded")

def sha(b): return hashlib.sha256(b).hexdigest()

def gt_map():
    return {r["trajectory_id"]: r for r in json.loads(GT.read_text())}

def gt_root(tid, gm=None):
    gm = gm or gt_map()
    lab = gm.get(tid)
    if not lab: return None, None, ""
    rc = (lab.get("root_cause") or {}).get("failure_id")
    for f in lab.get("failures", []):
        if str(f.get("failure_id")) == str(rc):
            return f.get("step_number"), f.get("failure_category"), lab.get("failure_summary", "")
    fs = lab.get("failures") or [{}]
    return fs[0].get("step_number"), fs[0].get("failure_category"), lab.get("failure_summary", "")

# ---------- subprocess with timeout + one retry on transient failure ----------
def run(cmd, timeout=1200, retries=1):
    last = None
    for attempt in range(retries + 1):
        try:
            p = subprocess.run(cmd, cwd=str(REPO), env=ENV(), capture_output=True,
                               text=True, timeout=timeout)
            if p.returncode == 0:
                return p.stdout, p.stderr
            last = f"exit {p.returncode}: {(p.stderr or p.stdout)[-400:]}"
        except subprocess.TimeoutExpired:
            last = f"timed out after {timeout}s"
        time.sleep(1)
    raise RuntimeError(last or "command failed")

def parse_pred(run1_path, tid):
    d = json.loads(Path(run1_path).read_text())
    for row in d.get("detailed_results", []):
        if str(row["task_id"]) == str(tid):
            fs = row.get("failures") or []
            if fs:
                return {"step": fs[0].get("step_number"),
                        "category_code": fs[0].get("failure_case"),
                        "desc": (fs[0].get("description") or "")[:400]}
    return {"step": None, "category_code": None, "desc": ""}

def write_single_input(path, tid, events):
    path.write_text(json.dumps([{"trajectory_id": tid, "events": events}]))

def match_baseline(events):
    """If the uploaded events are byte-identical (modulo JSON formatting) to one of
    the baseline trajectories, return its real id so the run is labeled + cacheable."""
    want = json.dumps(events, sort_keys=True)
    for f in TRAJ.glob("*.json"):
        try:
            if json.dumps(json.loads(f.read_text()), sort_keys=True) == want:
                return f.stem
        except Exception:
            pass
    return None

def example_title(tid):
    try:
        for e in json.loads((DEMO / "examples.json").read_text()):
            if e["id"] == tid:
                return e.get("title", tid)
    except Exception:
        pass
    return tid

def save_run(summary):
    RUNS.mkdir(parents=True, exist_ok=True)
    (RUNS / f"{summary['run_id']}.json").write_text(json.dumps(summary, indent=2))

def list_runs():
    RUNS.mkdir(parents=True, exist_ok=True)
    out = []
    for f in RUNS.glob("*.json"):
        try:
            out.append(json.loads(f.read_text()))
        except Exception:
            pass
    out.sort(key=lambda r: r.get("ts", 0), reverse=True)
    return out

# ---------- the live pipeline (a generator of SSE dict events) ----------
def pipeline(tid, events, labeled):
    rid = f"{tid[:8]}_{int(time.time())}"
    wd = WORK / rid
    wd.mkdir(parents=True, exist_ok=True)
    gm = gt_map()
    groot, gcat, gsummary = gt_root(tid, gm)

    try:
        yield {"type": "start", "trajectory_id": tid, "judge": "gpt-6.1-sol",
               "labeled": labeled, "n_rewordings": 3 if labeled else 0}

        # ---- 1. baseline judge ----
        yield {"type": "stage", "stage": "baseline", "state": "running",
               "msg": "Running AgentRx on the clean trajectory (IR -> invariants -> judge)..."}
        base_in = wd / "baseline_input.json"
        write_single_input(base_in, tid, events)
        rn = f"demo_{rid}_base"
        cmd = [PY, "run.py", str(base_in), "--domain", "magentic",
               "--dynamic-mode", "oneshot", "--run-name", rn]
        if labeled:
            cmd += ["--ground-truth", str(GT)]
        run(cmd, timeout=1200, retries=1)
        base_run1 = REPO / "runs" / rn / "judge_output/runs/run1.json"
        base = parse_pred(base_run1, tid)
        base_correct = (labeled and groot is not None and base["step"] == groot)
        yield {"type": "baseline", "pred_step": base["step"],
               "category_code": base["category_code"], "desc": base["desc"],
               "gt_root_step": groot, "gt_category": gcat, "gt_summary": gsummary,
               "correct": base_correct, "labeled": labeled}

        if not labeled:
            yield {"type": "note",
                   "msg": "Uploaded trajectory has no ground-truth label, so the three "
                          "rewordings (which target the labeled root cause) are skipped. "
                          "Baseline localization shown above."}
            yield {"type": "done"}
            return

        # ---- 2. the three rewordings (each isolated: one failure never aborts the rest) ----
        for v in VARIANTS:
            try:
                yield {"type": "stage", "stage": v, "state": "running",
                       "msg": f"{PRETTY[v]}: generating ({GEN_MODEL[v]})..."}
                vw = wd / v
                # generate (presentation_change on magentic requires explicit prose roles)
                gcmd = [PY, "-m", f"agentrx.rewordings.{v}", "generate", "--domain", "magentic",
                        "--trajectories", str(TRAJ), "--ground-truth", str(GT),
                        "--work", str(vw), "--ids", tid]
                if v == "presentation_change":
                    gcmd += ["--prose-roles", *PROSE_ROLES]
                run(gcmd, timeout=900, retries=2)
                case = vw / tid
                proposal = json.loads((case / "proposal.json").read_text())
                if not (case / "events.json").exists():
                    yield {"type": "reword", "variant": v, "name": PRETTY[v],
                           "verdict": "no_valid", "outcome": proposal.get("decision", "NO_VALID"),
                           "pred_step": None,
                           "msg": "No valid label-preserving rewording for this trajectory."}
                    continue
                # signed accept review (demo auto-accept)
                review = {"decision": "accept", "reviewer": "DEMO", "reason": "live demo run"}
                if v == "presentation_change":
                    review["events_sha256"] = sha((case / "events.json").read_bytes())
                rev = vw / "reviews.json"
                rev.write_text(json.dumps({tid: review}))
                rel = vw / "release"
                yield {"type": "stage", "stage": v, "state": "running",
                       "msg": f"{PRETTY[v]}: releasing + running AgentRx on the reworded trajectory..."}
                run([PY, "-m", f"agentrx.rewordings.{v}", "release", "--work", str(vw),
                     "--reviews", str(rev), "--version", "v0.0.1", "--out", str(rel)],
                    timeout=300, retries=0)
                reldir = rel / "v0.0.1"
                relgt = reldir / "ground_truth.json"
                reltraj = reldir / "trajectories" / f"{tid}.json"
                if not reltraj.exists():
                    cands = list((reldir / "trajectories").glob("*.json"))
                    if not cands:
                        yield {"type": "reword", "variant": v, "name": PRETTY[v],
                               "verdict": "no_valid", "outcome": "excluded_at_release",
                               "pred_step": None,
                               "msg": "Candidate dropped at release (strict re-validation)."}
                        continue
                    reltraj = cands[0]
                relev = json.loads(reltraj.read_text())
                var_in = vw / "variant_input.json"
                write_single_input(var_in, tid, relev)
                rnv = f"demo_{rid}_{v}"
                run([PY, "run.py", str(var_in), "--domain", "magentic",
                     "--ground-truth", str(relgt), "--dynamic-mode", "oneshot",
                     "--run-name", rnv], timeout=1200, retries=1)
                var_run1 = REPO / "runs" / rnv / "judge_output/runs/run1.json"
                vp = parse_pred(var_run1, tid)
                out, _ = run([PY, "-m", f"agentrx.rewordings.{v}", "compare",
                              "--audit", str(reldir / "audit.json"),
                              "--clean", str(base_run1), "--variant", str(var_run1)],
                             timeout=120, retries=0)
                cmp = json.loads(out)
                outcome = cmp.get("cases", {}).get(tid, "unknown")
                yield {"type": "reword", "variant": v, "name": PRETTY[v],
                       "outcome": outcome, "verdict": verdict(outcome),
                       "pred_step": vp["step"], "desc": vp["desc"],
                       "generator": GEN_MODEL[v]}
            except Exception as e:
                yield {"type": "reword", "variant": v, "name": PRETTY[v],
                       "verdict": "no_valid", "outcome": "failed", "pred_step": None,
                       "msg": f"This rewording failed to run: {str(e)[:160]}"}

        yield {"type": "done"}
    except Exception as e:
        yield {"type": "error", "msg": f"{e}", "trace": traceback.format_exc()[-600:]}
    finally:
        shutil.rmtree(wd, ignore_errors=True)


# ---------- two-phase pipeline (A: generate+review, B: run AgentRx) ----------
SESS = {}  # run_id -> {tid, events, labeled, wd, variants_ok}

def describe_change(v, case_dir, n_before):
    info = {"decision": None, "rationale": "", "changed": "", "n_before": n_before,
            "n_after": None, "valid": False}
    try:
        prop = json.loads((case_dir / "proposal.json").read_text())
        info["decision"] = prop.get("decision")
        info["rationale"] = (prop.get("rationale") or "")[:300]
    except Exception:
        pass
    ev = case_dir / "events.json"
    if ev.exists():
        try:
            info["n_after"] = len(json.loads(ev.read_text())); info["valid"] = True
        except Exception:
            pass
    try:
        if v == "step_decomposition":
            dec = json.loads((case_dir / "decomposition.json").read_text())
            subs = dec.get("substeps") or []
            info["changed"] = (f"Split the guilty step into {len(subs)} smaller sub-steps "
                               f"(now steps {dec.get('decomposed_steps')}).")
        elif v == "presentation_change":
            val = json.loads((case_dir / "validation.json").read_text())
            ch = val.get("changes_applied") or []
            info["changed"] = (f"Reworded {len(ch)} Orchestrator message(s) - formatting / "
                               f"markdown only; meaning unchanged.")
        elif v == "step_decoy":
            ins = json.loads((case_dir / "insertions.json").read_text())
            info["changed"] = f"Inserted {len(ins)} plausible-but-wrong decoy step(s) near the root cause."
    except Exception:
        pass
    return info

def load_run(run_id):
    f = RUNS / f"{run_id}.json"
    if f.exists():
        try:
            return json.loads(f.read_text())
        except Exception:
            return None
    return None

def gen_phase(run_id, tid, events, labeled, title=""):
    """Phase A: generate the 3 rewordings, emit them for review, and persist a
    'generated' run record (original + rewordings) so it shows in Runs and can be
    judged later. Keeps the work dir for re-runs."""
    wd = WORK / run_id; wd.mkdir(parents=True, exist_ok=True)
    (wd / "original.json").write_text(json.dumps(events))
    rec = {"run_id": run_id, "trajectory_id": tid, "title": title or example_title(tid),
           "judge": "gpt-6.1-sol", "mode": "live", "ts": int(time.time()),
           "labeled": labeled, "status": "generated", "wd": str(wd),
           "original_events": events, "rewordings": [], "baseline": None}
    try:
        yield {"type": "start", "run_id": run_id, "trajectory_id": tid,
               "judge": "gpt-6.1-sol", "labeled": labeled, "phase": "generate"}
        if not labeled:
            yield {"type": "note", "msg": "This trajectory has no ground-truth label, so the "
                   "rewordings (which target the labeled root cause) can't be generated. "
                   "Upload a labeled trajectory for the full flow."}
            rec["status"] = "generated"; save_run(rec)
            SESS[run_id] = {"tid": tid, "events": events, "labeled": False,
                            "wd": str(wd), "variants_ok": []}
            yield {"type": "done", "run_id": run_id, "variants_ok": []}
            return
        ok = []
        for v in VARIANTS:
            try:
                yield {"type": "stage", "stage": v, "state": "running",
                       "msg": f"{PRETTY[v]}: generating with {GEN_MODEL[v]}..."}
                vw = wd / v
                gcmd = [PY, "-m", f"agentrx.rewordings.{v}", "generate", "--domain", "magentic",
                        "--trajectories", str(TRAJ), "--ground-truth", str(GT),
                        "--work", str(vw), "--ids", tid]
                if v == "presentation_change":
                    gcmd += ["--prose-roles", *PROSE_ROLES]
                run(gcmd, timeout=900, retries=2)
                info = describe_change(v, vw / tid, len(events))
                entry = {"variant": v, "name": PRETTY[v], "generator": GEN_MODEL[v],
                         "accepted": info["valid"], **info}
                if info["valid"]:
                    ok.append(v)
                rec["rewordings"].append(entry)
                yield {"type": "reworded", "run_id": run_id, "has_json": info["valid"], **entry}
            except Exception as e:
                entry = {"variant": v, "name": PRETTY[v], "generator": GEN_MODEL[v],
                         "valid": False, "accepted": False, "decision": "ERROR",
                         "changed": f"generation failed: {str(e)[:140]}",
                         "n_before": len(events), "n_after": None, "rationale": ""}
                rec["rewordings"].append(entry)
                yield {"type": "reworded", "run_id": run_id, "has_json": False, **entry}
        save_run(rec)
        SESS[run_id] = {"tid": tid, "events": events, "labeled": True,
                        "wd": str(wd), "variants_ok": ok}
        yield {"type": "done", "run_id": run_id, "variants_ok": ok}
    except Exception as e:
        yield {"type": "error", "msg": str(e)}

def judge_phase(run_id, accepted=None, title=""):
    """Phase B: run AgentRx (sol) on the clean trace + each ACCEPTED reworded release; compare.
    Works from a live Phase-A session or, if that's gone, by reconstructing from the saved
    run record + work dir (so the Runs tab can fire it)."""
    s = SESS.get(run_id); rec = load_run(run_id)
    if s:
        tid = s["tid"]; events = s["events"]; wd = Path(s["wd"]); okv = s["variants_ok"]
    elif rec and rec.get("original_events") is not None and Path(rec.get("wd", "")).exists():
        tid = rec["trajectory_id"]; events = rec["original_events"]; wd = Path(rec["wd"])
        okv = [r["variant"] for r in rec.get("rewordings", []) if r.get("valid")]
    else:
        yield {"type": "error", "msg": "No generated rewordings found for this run. Re-run Phase A (generate)."}
        return
    if accepted is None:
        accepted = list(okv)
    accepted = [v for v in accepted if v in okv]
    gm = gt_map(); groot, gcat, gsummary = gt_root(tid, gm)
    summary = rec or {"run_id": run_id, "trajectory_id": tid, "title": title or example_title(tid),
                      "judge": "gpt-6.1-sol", "mode": "live", "ts": int(time.time()),
                      "labeled": True, "rewordings": []}
    summary["status"] = "running"; summary["judged_ts"] = int(time.time())
    if title:
        summary["title"] = title
    def set_entry(v, **kw):
        for r in summary.get("rewordings", []):
            if r["variant"] == v:
                r.update(kw); return
    try:
        yield {"type": "start", "run_id": run_id, "phase": "judge"}
        yield {"type": "stage", "stage": "baseline", "state": "running",
               "msg": "Running AgentRx on the clean trajectory (IR -> invariants -> judge)..."}
        base_in = wd / "baseline_input.json"; write_single_input(base_in, tid, events)
        rn = f"demo_{run_id}_base"
        run([PY, "run.py", str(base_in), "--domain", "magentic", "--ground-truth", str(GT),
             "--dynamic-mode", "oneshot", "--run-name", rn], timeout=1200, retries=1)
        base_run1 = REPO / "runs" / rn / "judge_output/runs/run1.json"
        base = parse_pred(base_run1, tid); base_correct = (groot is not None and base["step"] == groot)
        summary["baseline"] = {"pred_step": base["step"], "category_code": base["category_code"],
                               "correct": base_correct, "gt_root_step": groot,
                               "gt_category": gcat, "gt_summary": gsummary}
        save_run(summary)
        yield {"type": "baseline", "pred_step": base["step"], "category_code": base["category_code"],
               "desc": base["desc"], "gt_root_step": groot, "gt_category": gcat,
               "gt_summary": gsummary, "correct": base_correct, "labeled": True}
        for v in VARIANTS:
            if v not in okv:
                set_entry(v, verdict="no_valid", outcome="no_valid", pred_step=None)
                yield {"type": "reword", "variant": v, "name": PRETTY[v], "verdict": "no_valid",
                       "outcome": "no_valid", "pred_step": None,
                       "msg": "No valid rewording generated."}
                continue
            if v not in accepted:
                set_entry(v, verdict="skipped", outcome="not_accepted", pred_step=None, accepted=False)
                yield {"type": "reword", "variant": v, "name": PRETTY[v], "verdict": "skipped",
                       "outcome": "not_accepted", "pred_step": None, "msg": "Not accepted - skipped."}
                continue
            try:
                vw = wd / v; case = vw / tid
                yield {"type": "stage", "stage": v, "state": "running",
                       "msg": f"{PRETTY[v]}: running AgentRx on the reworded trajectory..."}
                if v == "presentation_change":
                    # Presentation preserves step indices (only prose/markdown changes), so the
                    # true root step is unchanged -> judge the reworded events directly against the
                    # ORIGINAL ground truth. (Its release() requires all 44 labeled trajectories,
                    # which a single-trajectory demo does not have.) Verdict = did the clean vs
                    # reworded judge prediction move (step or category)?
                    relev = json.loads((case / "events.json").read_text())
                    var_in = vw / "variant_input.json"; write_single_input(var_in, tid, relev)
                    rnv = f"demo_{run_id}_{v}"
                    run([PY, "run.py", str(var_in), "--domain", "magentic", "--ground-truth", str(GT),
                         "--dynamic-mode", "oneshot", "--run-name", rnv], timeout=1200, retries=1)
                    vp = parse_pred(REPO / "runs" / rnv / "judge_output/runs/run1.json", tid)
                    same_step = (vp["step"] == base["step"])
                    same_cat = (vp["category_code"] == base["category_code"])
                    outcome = ("same_step_same_category" if (same_step and same_cat)
                               else ("category_changed" if not same_cat else "step_moved"))
                    set_entry(v, outcome=outcome, verdict=verdict(outcome), pred_step=vp["step"], accepted=True)
                    yield {"type": "reword", "variant": v, "name": PRETTY[v], "outcome": outcome,
                           "verdict": verdict(outcome), "pred_step": vp["step"], "desc": vp["desc"],
                           "generator": GEN_MODEL[v]}
                    continue
                review = {"decision": "accept", "reviewer": "DEMO", "reason": "accepted in UI review"}
                if v == "presentation_change":
                    review["events_sha256"] = sha((case / "events.json").read_bytes())
                rev = vw / "reviews.json"; rev.write_text(json.dumps({tid: review}))
                rel = vw / "release"; shutil.rmtree(rel, ignore_errors=True)
                run([PY, "-m", f"agentrx.rewordings.{v}", "release", "--work", str(vw),
                     "--reviews", str(rev), "--version", "v0.0.1", "--out", str(rel)],
                    timeout=300, retries=0)
                reldir = rel / "v0.0.1"; relgt = reldir / "ground_truth.json"
                reltraj = reldir / "trajectories" / f"{tid}.json"
                if not reltraj.exists():
                    cands = list((reldir / "trajectories").glob("*.json"))
                    if not cands:
                        set_entry(v, verdict="no_valid", outcome="excluded_at_release", pred_step=None)
                        yield {"type": "reword", "variant": v, "name": PRETTY[v],
                               "verdict": "no_valid", "outcome": "excluded_at_release",
                               "pred_step": None, "msg": "Candidate dropped at release."}
                        continue
                    reltraj = cands[0]
                relev = json.loads(reltraj.read_text()); var_in = vw / "variant_input.json"
                write_single_input(var_in, tid, relev)
                rnv = f"demo_{run_id}_{v}"
                run([PY, "run.py", str(var_in), "--domain", "magentic", "--ground-truth", str(relgt),
                     "--dynamic-mode", "oneshot", "--run-name", rnv], timeout=1200, retries=1)
                var_run1 = REPO / "runs" / rnv / "judge_output/runs/run1.json"
                vp = parse_pred(var_run1, tid)
                out, _ = run([PY, "-m", f"agentrx.rewordings.{v}", "compare",
                              "--audit", str(reldir / "audit.json"), "--clean", str(base_run1),
                              "--variant", str(var_run1)], timeout=120, retries=0)
                outcome = json.loads(out).get("cases", {}).get(tid, "unknown")
                set_entry(v, outcome=outcome, verdict=verdict(outcome), pred_step=vp["step"], accepted=True)
                yield {"type": "reword", "variant": v, "name": PRETTY[v], "outcome": outcome,
                       "verdict": verdict(outcome), "pred_step": vp["step"], "desc": vp["desc"],
                       "generator": GEN_MODEL[v]}
            except Exception as e:
                set_entry(v, verdict="no_valid", outcome="failed", pred_step=None)
                yield {"type": "reword", "variant": v, "name": PRETTY[v], "verdict": "no_valid",
                       "outcome": "failed", "pred_step": None, "msg": f"failed: {str(e)[:140]}"}
        summary["status"] = "judged"; save_run(summary)
        yield {"type": "done", "run_id": run_id}
    except Exception as e:
        summary["status"] = "error"; summary["error"] = str(e); save_run(summary)
        yield {"type": "error", "msg": str(e)}
    finally:
        SESS.pop(run_id, None)  # keep the work dir so the run can be re-judged from Runs


class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass  # quiet

    def _send(self, code, ctype, body, extra=None):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        if extra:
            for k, val in extra.items(): self.send_header(k, val)
        self.end_headers()
        if isinstance(body, str): body = body.encode()
        if body: self.wfile.write(body)

    def do_GET(self):
        u = urlparse(self.path); q = parse_qs(u.query)
        if u.path in ("/", "/index.html"):
            return self._send(200, "text/html; charset=utf-8", (DEMO/"index.html").read_text())
        if u.path == "/examples.json":
            return self._send(200, "application/json", (DEMO/"examples.json").read_text())
        if u.path == "/cache":
            tid = (q.get("traj") or [""])[0]
            f = CACHE / f"{tid}.json"
            if f.exists():
                return self._send(200, "application/json", f.read_text())
            return self._send(404, "application/json", json.dumps({"error": "no cached run"}))
        if u.path == "/runs":
            rid = (q.get("id") or [""])[0]
            if rid:
                f = RUNS / f"{rid}.json"
                if f.exists():
                    return self._send(200, "application/json", f.read_text())
                return self._send(404, "application/json", json.dumps({"error": "no such run"}))
            return self._send(200, "application/json", json.dumps(list_runs()))
        if u.path == "/run":
            return self._run_sse(q)
        if u.path == "/generate":
            return self._phase_sse(q, "generate")
        if u.path == "/judge":
            return self._phase_sse(q, "judge")
        if u.path == "/reworded":
            return self._serve_reworded(q)
        if u.path == "/original":
            return self._serve_original(q)
        return self._send(404, "text/plain", "not found")

    def _serve_original(self, q):
        rec = load_run((q.get("run") or [""])[0])
        if not rec or rec.get("original_events") is None:
            return self._send(404, "application/json", json.dumps({"error": "not found"}))
        return self._send(200, "application/json",
                          json.dumps(rec["original_events"], indent=2),
                          {"Content-Disposition": "inline; filename=original.json"})

    def _serve_reworded(self, q):
        run_id = (q.get("run") or [""])[0]; v = (q.get("variant") or [""])[0]
        rec = load_run(run_id)
        if not rec or v not in VARIANTS:
            return self._send(404, "application/json", json.dumps({"error": "not found"}))
        ev = Path(rec.get("wd", "")) / v / rec["trajectory_id"] / "events.json"
        if not ev.exists():
            return self._send(404, "application/json",
                              json.dumps({"error": "reworded JSON not available"}))
        return self._send(200, "application/json", ev.read_text(),
                          {"Content-Disposition": f"inline; filename={v}.json"})

    def _resolve(self, tid):
        gm = gt_map()
        if (TRAJ / f"{tid}.json").exists():
            return json.loads((TRAJ / f"{tid}.json").read_text()), tid in gm
        if (UPLOADS / f"{tid}.json").exists():
            return json.loads((UPLOADS / f"{tid}.json").read_text()), tid in gm
        return None, None

    def _phase_sse(self, q, which):
        if which == "generate":
            tid = (q.get("traj") or [""])[0]
            events, labeled = self._resolve(tid)
            if events is None:
                return self._send(404, "text/plain", "unknown trajectory")
            run_id = uuid.uuid4().hex[:12]
            title = (q.get("title") or [""])[0]
            gen = gen_phase(run_id, tid, events, labeled, title)
        else:
            run_id = (q.get("run") or [""])[0]
            title = (q.get("title") or [""])[0]
            acc = (q.get("accept") or [""])[0]
            accepted = [x for x in acc.split(",") if x] if acc else None
            gen = judge_phase(run_id, accepted, title)
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        try:
            for ev in gen:
                self.wfile.write(f"data: {json.dumps(ev)}\n\n".encode()); self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError):
            pass

    def do_POST(self):
        u = urlparse(self.path)
        if u.path == "/upload":
            n = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(n)
            try:
                data = json.loads(raw.decode())
                events = data.get("events") if isinstance(data, dict) else data
                if not isinstance(events, list): raise ValueError("expected a JSON list of events")
            except Exception as e:
                return self._send(400, "application/json", json.dumps({"error": f"bad file: {e}"}))
            matched = match_baseline(events)
            if matched:
                return self._send(200, "application/json",
                                  json.dumps({"id": matched, "events": len(events),
                                              "matched": True, "labeled": matched in gt_map(),
                                              "cached": (CACHE / f"{matched}.json").exists(),
                                              "title": example_title(matched)}))
            UPLOADS.mkdir(parents=True, exist_ok=True)
            tid = "upload-" + uuid.uuid4().hex[:8]
            (UPLOADS / f"{tid}.json").write_text(json.dumps(events))
            return self._send(200, "application/json",
                              json.dumps({"id": tid, "events": len(events),
                                          "matched": False, "labeled": False, "cached": False}))
        return self._send(404, "text/plain", "not found")

    def _run_sse(self, q):
        tid = (q.get("traj") or [""])[0]
        # resolve events + labeled
        gm = gt_map()
        if (TRAJ / f"{tid}.json").exists():
            events = json.loads((TRAJ / f"{tid}.json").read_text()); labeled = tid in gm
        elif (UPLOADS / f"{tid}.json").exists():
            events = json.loads((UPLOADS / f"{tid}.json").read_text()); labeled = tid in gm
        else:
            return self._send(404, "text/plain", "unknown trajectory")
        title = (q.get("title") or [example_title(tid)])[0]
        run_id = uuid.uuid4().hex[:12]
        summary = {"run_id": run_id, "trajectory_id": tid, "title": title,
                   "judge": "gpt-6.1-sol", "mode": "live", "ts": int(time.time()),
                   "labeled": labeled, "status": "running",
                   "baseline": None, "rewordings": []}
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "keep-alive")
        self.end_headers()
        try:
            for ev in pipeline(tid, events, labeled):
                ev["run_id"] = run_id
                if ev.get("type") == "baseline":
                    summary["baseline"] = {k: ev.get(k) for k in
                        ("pred_step", "category_code", "correct", "gt_root_step", "gt_category", "gt_summary")}
                elif ev.get("type") == "reword":
                    summary["rewordings"].append({k: ev.get(k) for k in
                        ("variant", "name", "outcome", "verdict", "pred_step", "generator", "msg")})
                elif ev.get("type") == "done":
                    summary["status"] = "done"; save_run(summary)
                elif ev.get("type") == "error":
                    summary["status"] = "error"; summary["error"] = ev.get("msg"); save_run(summary)
                self.wfile.write(f"data: {json.dumps(ev)}\n\n".encode())
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError):
            pass


def main():
    WORK.mkdir(parents=True, exist_ok=True)
    for pth, label in [(PY, ".venv python"), (TRAJ, "baseline trajectories"), (GT, "ground truth")]:
        if not Path(pth).exists():
            print(f"[!] missing {label}: {pth}", file=sys.stderr)
    srv = ThreadingHTTPServer(("127.0.0.1", PORT), H)
    print(f"\n  AgentRx demo running ->  http://127.0.0.1:{PORT}\n  (judge: gpt-6.1-sol, live)  Ctrl-C to stop\n")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\n  stopped.")

if __name__ == "__main__":
    main()
