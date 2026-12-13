# SPDX-License-Identifier: MIT
# Copyright (c) 2026 AI Kit LLC
"""Reference grader for the beam-mini demo task (not used by the agent).

Usage: python grader.py <workdir>   -> prints a JSON score, exit 0.
Independent solution: closed-form reactions, shear-zero search for the moment,
and double integration of M/EI for deflection (no external libraries).
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))


def reference():
  b = json.load(open(os.path.join(HERE, "data", "beam.json")))
  L, w, pts = b["span_m"], b["uniform_load_kN_per_m"], [(p["magnitude_kN"], p["position_m"]) for p in b["point_loads"]]
  EI = b["elastic_modulus_GPa"] * 1e6 * b["second_moment_of_area_cm4"] * 1e-8  # kN/m^2 * m^4 = kN*m^2
  total = w * L + sum(p for p, _ in pts)
  rb = (w * L * L / 2 + sum(p * a for p, a in pts)) / L
  ra = total - rb

  def moment(x):
    m = ra * x - w * x * x / 2
    for p, a in pts:
      if x > a:
        m -= p * (x - a)
    return m

  n = 60000
  xs = [L * i / n for i in range(n + 1)]
  ms = [moment(x) for x in xs]
  imax = max(range(n + 1), key=lambda i: ms[i])
  # deflection: v'' = -M/EI ; integrate twice, fix constants with v(0)=v(L)=0
  h = L / n
  slope, v = [0.0], [0.0]
  for i in range(1, n + 1):
    slope.append(slope[-1] - (ms[i - 1] + ms[i]) / 2 / EI * h)
  for i in range(1, n + 1):
    v.append(v[-1] + (slope[i - 1] + slope[i]) / 2 * h)
  c = -v[-1] / L
  defl = [v[i] + c * xs[i] for i in range(n + 1)]
  dmax = max(abs(d) for d in defl) * 1000
  return {"reaction_left_kN": ra, "reaction_right_kN": rb, "max_moment_kNm": ms[imax],
          "max_moment_position_m": xs[imax], "max_deflection_mm": dmax, "deflection_ok": dmax <= L * 1000 / 360}


def grade(workdir):
  ref = reference()
  out = {"checks": {}, "reference": {k: (round(v, 3) if isinstance(v, float) else v) for k, v in ref.items()}}
  try:
    got = json.load(open(os.path.join(workdir, "output", "results.json")))
  except Exception as exc:  # missing or invalid
    out.update(score=0.0, error=f"results.json: {type(exc).__name__}")
    return out
  tol = {"reaction_left_kN": 0.01, "reaction_right_kN": 0.01, "max_moment_kNm": 0.01,
         "max_moment_position_m": 0.03, "max_deflection_mm": 0.03}
  for k, t in tol.items():
    try:
      ok = abs(float(got[k]) - ref[k]) <= t * max(1e-9, abs(ref[k]))
    except Exception:
      ok = False
    out["checks"][k] = ok
  out["checks"]["deflection_ok"] = got.get("deflection_ok") is ref["deflection_ok"]
  rep = os.path.join(workdir, "output", "report.md")
  out["checks"]["report_md"] = os.path.isfile(rep) and os.path.getsize(rep) > 200
  out["score"] = round(sum(out["checks"].values()) / len(out["checks"]), 3)
  return out


if __name__ == "__main__":
  print(json.dumps(grade(sys.argv[1]), indent=2))
