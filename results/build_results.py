#!/usr/bin/env python3
"""Build the public results/ folder for tony-aikit/aikit-pele-harness from local run outputs.

Only scores, token counts, timings, harness settings and tool-call names are exported.
Task text, agent messages, tool arguments/outputs, deliverables and grader details are
competition data (Kaggle rules 7.b) and are never copied.
"""
import csv, glob, json, os, re, shutil
from datetime import datetime
from zoneinfo import ZoneInfo

ROOT = "/workspace/kaggle-pele"
OUT = "/workspace/kaggle-pele/aikit-pele-harness/results"
CT = ZoneInfo("America/Chicago")
P_IN, P_CACHE, P_OUT = 0.75e-6, 0.075e-6, 3.75e-6

def est(t):
    if not t: return None
    return round((t["input"] - t["cache"]) * P_IN + t["cache"] * P_CACHE + t["output"] * P_OUT, 4)

def ct(iso):
    if not iso: return None
    d = datetime.fromisoformat(iso.replace("Z", "+00:00"))
    return d.astimezone(CT).strftime("%Y-%m-%d %H:%M CT")

# runner timeline (local CT) from the launcher logs
timeline = {}
for f in glob.glob(f"{ROOT}/run-*.log") + glob.glob(f"{ROOT}/runs/_envfail-1213/run-*.log"):
    for line in open(f, errors="ignore"):
        m = re.match(r"(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d) (START|END|STOPPED) (\S+) (\S+)", line)
        if m:
            ts, ev, arm, task = m.groups()
            timeline.setdefault((arm, task), []).append((ts, ev, os.path.basename(f)))

def run_dirs():
    out = []
    for d in sorted(glob.glob(f"{ROOT}/runs/*/")):
        if os.path.exists(d + "results.json"): out.append(d.rstrip("/"))
    for d in sorted(glob.glob(f"{ROOT}/runs/_envfail-1213/*/")):
        if os.path.exists(d + "results.json"): out.append(d.rstrip("/"))
    return out

def traj_for(run, task):
    p = f"{run}/artifacts/{task}/trajectory.json"
    return p if os.path.exists(p) else None

def agent_logs(run, task):
    return sorted(glob.glob(f"{run}/attempt*/jobs/dev/{task}__*/agent/aikit-*.txt"))

def step_index(tj):
    x = json.load(open(tj))
    rows = []
    for s in x.get("steps", []):
        calls = s.get("tool_calls") or []
        obs = (s.get("observation") or {}).get("results") or []
        exits = []
        for o in obs:
            c = o.get("content")
            if isinstance(c, str):
                m = re.match(r"exit_code=(-?\d+)", c)
                exits.append(int(m.group(1)) if m else None)
        rows.append({
            "step": s.get("step_id"),
            "source": s.get("source"),
            "tools": [c.get("function_name") for c in calls],
            "exit_codes": exits,
            "message_chars": len(s.get("message") or ""),
        })
    return x, rows

def harness_events(run, task):
    ev = {"verify_enabled": None, "call_budget": None, "tool_calls": {}, "verify_checkpoint": 0,
          "verify_rounds": 0, "call_budget_reached": False, "stop": None,
          "mcp_servers": None, "mcp_tools": None, "mcp_mode": None}
    files = agent_logs(run, task)
    if not files: return None
    txt = "\n".join(open(f, errors="ignore").read() for f in files)
    m = re.search(r"harness: verify=(True|False) budget=(\d+)\+(\d+)", txt)
    if m:
        ev["verify_enabled"] = m.group(1) == "True"
        ev["call_budget"] = f"{m.group(2)}+{m.group(3)}"
    m = re.search(r"mcp_servers=(\d+) mcp_tools=(\d+) mcp_mode=(\w+)", txt)
    if m:
        ev["mcp_servers"], ev["mcp_tools"], ev["mcp_mode"] = (
            int(m.group(1)), int(m.group(2)), m.group(3))
    for name in re.findall(
        r"^harness: ([A-Za-z0-9_-]+__[A-Za-z0-9_-]+"
        r"|bash|read_file|write_file|edit_file|mcp_find|mcp_call|model)\b",
        txt, re.M):
        ev["tool_calls"][name] = ev["tool_calls"].get(name, 0) + 1
    ev["verify_checkpoint"] = len(re.findall(r"harness: verify checkpoint", txt))
    ev["verify_rounds"] = len(re.findall(r"harness: verify round", txt))
    ev["call_budget_reached"] = bool(re.search(r"call budget reached", txt))
    return ev

def short_status(t):
    if t.get("measured"): return t.get("status") or "ok"
    s = (t.get("status") or "").lower()
    if "image did not build" in s or "build" in s: return "unmeasured: task image did not build (environment)"
    if "no trial" in s or "harbor failed" in s: return "unmeasured: evaluator failed (environment)"
    if "not started" in s: return "unmeasured: harness exited before model output (environment)"
    if "cancel" in s or "interrupt" in s or "stopped" in s: return "unmeasured: run interrupted"
    return "unmeasured: environment failure"

runs = []
for d in run_dirs():
    rid = os.path.relpath(d, f"{ROOT}/runs").replace("/", "__")
    res = json.load(open(f"{d}/results.json"))
    exp = json.load(open(f"{d}/export.json")) if os.path.exists(f"{d}/export.json") else {}
    h = exp.get("harness", {})
    for t in res.get("tasks", []):
        task = t["id"]
        arm = {"aikit-b0": "b0", "aikit-v1": "v1", "aikit-v2-content": "v2c"}.get(res.get("submission"), res.get("submission"))
        rec = {
            "run_id": rid if len(res["tasks"]) == 1 else f"{rid}__{task}",
            "source_dir": "runs/" + os.path.relpath(d, f"{ROOT}/runs"),
            "arm": arm, "submission": res.get("submission"), "task": task,
            "measured": bool(t.get("measured")),
            "score": t.get("score") if t.get("measured") else None,
            "status": short_status(t),
            "model": (res.get("model") or "").split("/")[-1],
            "judge_model": res.get("judge_model"),
            "finished_utc": res.get("date"), "finished_ct": ct(res.get("date")),
            "wall_seconds": t.get("seconds"),
            "tokens": t.get("tokens"),
            "cost_proxy_usd": est(t.get("tokens")) if t.get("measured") else None,
            "harness_commit": (h.get("commit") or "")[:7] or None,
            "harness_dirty": h.get("dirty"),
        }
        # launcher start time: latest START for this arm/task at or before the finish time
        fin = datetime.fromisoformat(res["date"].replace("Z", "+00:00")).astimezone(CT).replace(tzinfo=None) if res.get("date") else None
        starts = [datetime.fromisoformat(x[0]) for x in timeline.get((arm, task), []) if x[1] == "START"]
        starts = [x for x in starts if fin and x <= fin]
        st = max(starts) if starts else None
        # a start more than 3 h before the finish belongs to an earlier attempt; leave it unknown
        if st and (fin - st).total_seconds() > 3 * 3600: st = None
        rec["started_ct"] = st.strftime("%Y-%m-%d %H:%M CT") if st else None
        tj = traj_for(d, task)
        if tj and rec["measured"]:
            x, rows = step_index(tj)
            rec["trajectory_steps"] = len(rows)
            rec["stop_condition"] = x.get("notes")
            rec["_steps"] = rows
            rec["_traj_agent"] = x.get("agent")
            rec["_final_metrics"] = x.get("final_metrics")
        rec["harness_events"] = harness_events(d, task)
        runs.append(rec)

if os.path.isdir(OUT): shutil.rmtree(OUT)
os.makedirs(f"{OUT}/records")

index = []
for r in runs:
    rd = f"{OUT}/records/{r['run_id']}"
    os.makedirs(rd, exist_ok=True)
    pub = {k: v for k, v in r.items() if not k.startswith("_")}
    json.dump(pub, open(f"{rd}/result.json", "w"), indent=1)
    if "_steps" in r:
        json.dump({"run_id": r["run_id"], "agent": r.get("_traj_agent"), "final_metrics": r.get("_final_metrics"),
                   "note": "Step index only: tool names, exit codes and message lengths. Messages, tool arguments and outputs are competition data and are not published.",
                   "steps": r["_steps"]}, open(f"{rd}/steps.json", "w"), indent=1)
    index.append({k: pub.get(k) for k in ("run_id", "arm", "task", "measured", "score", "status", "finished_ct")})
json.dump(index, open(f"{OUT}/records/index.json", "w"), indent=1)

def find(rid, task=None):
    for r in runs:
        if r["run_id"] in (rid, f"{rid}__{task}") and (task is None or r["task"] == task): return r
    raise SystemExit(f"missing {rid}")

PAIRS = [
 ("fire-test-validation-memo", "b0-fire-test-validation-memo", "v1-fire-test-validation-memo"),
 ("landscape-sheet-revision", "b0-landscape-sheet-revision", "v1-landscape-sheet-revision"),
 ("data-hall-mep-routing", "b0-data-hall-mep-routing", "v1-data-hall-mep-routing"),
 ("wind-diaphragm-shear", "b0-wind-diaphragm-shear", "v1-wind-diaphragm-shear"),
 ("foundation-strategy", "b0-foundation-strategy", "v1-foundation-strategy"),
 ("seismic-diaphragm-shear", "b0-seismic-diaphragm-shear", "v1-seismic-diaphragm-shear"),
 ("footing-settlement-verification", "b0-footing-serial2", "v1-footing-serial2"),
 ("shoring-design-verification", "b0-shoring-1213", "v1-shoring-1213"),
]
rows = []
for i, (task, b, v) in enumerate(PAIRS, 1):
    rb, rv = find(b, task), find(v, task)
    assert rb["measured"] and rv["measured"], task
    tb, tv = rb["tokens"], rv["tokens"]
    rows.append({
        "pair": i, "task": task,
        "baseline_run": b, "harness_run": v,
        "baseline_score": rb["score"], "harness_score": rv["score"], "delta": round(rv["score"] - rb["score"], 6),
        "baseline_cost_proxy_usd": rb["cost_proxy_usd"], "harness_cost_proxy_usd": rv["cost_proxy_usd"],
        "baseline_tokens_in": tb["input"], "baseline_tokens_cached": tb["cache"], "baseline_tokens_out": tb["output"],
        "harness_tokens_in": tv["input"], "harness_tokens_cached": tv["cache"], "harness_tokens_out": tv["output"],
        "baseline_wall_s": rb["wall_seconds"], "harness_wall_s": rv["wall_seconds"],
        "baseline_steps": rb.get("trajectory_steps"), "harness_steps": rv.get("trajectory_steps"),
        "baseline_started_ct": rb["started_ct"], "baseline_finished_ct": rb["finished_ct"], "harness_started_ct": rv["started_ct"], "harness_finished_ct": rv["finished_ct"],
        "model": rb["model"], "judge_model": rb["judge_model"],
        "baseline_harness_commit": rb["harness_commit"], "harness_commit": rv["harness_commit"],
    })

with open(f"{OUT}/paired-results.csv", "w", newline="") as f:
    w = csv.DictWriter(f, fieldnames=list(rows[0].keys())); w.writeheader(); w.writerows(rows)
json.dump(rows, open(f"{OUT}/paired-results.json", "w"), indent=1)

def agg(sel):
    b = sum(r["baseline_score"] for r in sel) / len(sel)
    v = sum(r["harness_score"] for r in sel) / len(sel)
    cb = sum(r["baseline_cost_proxy_usd"] for r in sel); cv = sum(r["harness_cost_proxy_usd"] for r in sel)
    return {"n_tasks": len(sel), "baseline_mean": round(b, 4), "harness_mean": round(v, 4), "delta": round(v - b, 4),
            "baseline_cost_proxy_usd": round(cb, 3), "harness_cost_proxy_usd": round(cv, 3),
            "cost_proxy_delta_pct": round((cv / cb - 1) * 100, 1)}

# repeats: second runs of the same arm/task
repeats = []
for rid, task, note in [
  ("b0-foundation-strategy-n2", "foundation-strategy", "baseline repeat n2"),
  ("v1-foundation-strategy-n2", "foundation-strategy", "harness repeat n2 (graded again from saved deliverables)"),
  ("v1-wind-diaphragm-shear-n2", "wind-diaphragm-shear", "harness repeat n2"),
  ("v2c-wind-diaphragm-shear", "wind-diaphragm-shear", "content-nudge variant n1 (dropped)"),
  ("v2c-fire-test-validation-memo", "fire-test-validation-memo", "content-nudge variant n1 (dropped)"),
  ("v2c-n2", "wind-diaphragm-shear", "content-nudge variant n2 (dropped)"),
  ("v2c-n2", "fire-test-validation-memo", "content-nudge variant n2 (dropped)"),
]:
    r = find(rid, task)
    repeats.append({"run_id": r["run_id"], "arm": r["arm"], "task": task, "note": note, "score": r["score"],
                    "cost_proxy_usd": r["cost_proxy_usd"], "wall_seconds": r["wall_seconds"], "finished_ct": r["finished_ct"]})

unmeasured = [{"run_id": r["run_id"], "arm": r["arm"], "task": r["task"], "status": r["status"], "finished_ct": r["finished_ct"]}
              for r in runs if not r["measured"]]

summary = {
  "generated_from": "local run outputs (runs/*/results.json, artifacts/*/trajectory.json, agent harness logs)",
  "setup": {"model": "gemini-3.5-flash-lite (Gemini API free tier; not a competition model)",
            "judge": "gemini-3.1-flash-lite (not the official Claude Opus 5.5 judge)",
            "runs_per_arm_per_task": 1, "call_budget": "40 (+8 for harness verify rounds)",
            "baseline": "aikit-b0: same loop, verification off", "harness": "aikit-v1: verification layer on"},
  "cost_proxy": "hypothetical list price, USD: (input-cached)*0.75/M + cached*0.075/M + output*3.75/M (gemini-3.8-flash list). Actual spend $0.00.",
  "bar": {"score_gain_min": 0.05, "cost_increase_max_pct": 30},
  "aggregates": {"eight_tasks_n1": agg(rows), "seven_tasks_n1": agg(rows[:7]), "six_tasks_n1": agg(rows[:6])},
  "pairs": rows,
  "repeats_and_dropped_variants": repeats,
  "unmeasured_attempts": unmeasured,
  "actual_spend_usd": 0.0,
}
summary["bar"]["eight_task_gain_met"] = summary["aggregates"]["eight_tasks_n1"]["delta"] >= 0.05
summary["bar"]["cost_rule_met"] = summary["aggregates"]["eight_tasks_n1"]["cost_proxy_delta_pct"] <= 30
json.dump(summary, open(f"{OUT}/summary.json", "w"), indent=1)
print(json.dumps(summary["aggregates"], indent=1))
print("runs exported:", len(runs), "unmeasured:", len(unmeasured))
for u in unmeasured: print("  ", u)
