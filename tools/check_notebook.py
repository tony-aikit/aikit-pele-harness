#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 AI Kit LLC
"""Structure and safety check for notebooks/*.ipynb. Needs no API key and no network.

Fails when: the file is not valid nbformat; a code cell does not parse as Python (IPython
`!` and `%` lines are ignored); a cell carries outputs or an execution count; a secret-like
literal appears; the Colab badge does not point at this repo; or the notebook does not read
the key through Colab Secrets (userdata.get).
"""
import ast
import glob
import re
import sys

import nbformat

REPO = "tony-aikit/aikit-pele-harness"
SECRET = re.compile(r"AIza[0-9A-Za-z_-]{20,}|\bhf_[A-Za-z0-9]{20,}|\bsk-[A-Za-z0-9_-]{20,}|gh[pousr]_[A-Za-z0-9]{20,}")


def check(path):
  errors = []
  nb = nbformat.read(path, as_version=4)
  try:
    nbformat.validate(nb)
  except Exception as exc:  # jsonschema ValidationError
    errors.append(f"invalid nbformat: {str(exc)[:160]}")
  text = "\n".join(c.source for c in nb.cells)
  for i, cell in enumerate(nb.cells):
    if cell.cell_type != "code":
      continue
    if cell.get("outputs") or cell.get("execution_count"):
      errors.append(f"cell {i}: has outputs or an execution count (clear outputs before committing)")
    src = "\n".join(
        l if not l.lstrip().startswith(("!", "%")) else l[: len(l) - len(l.lstrip())] + "pass"
        for l in cell.source.splitlines())
    try:
      ast.parse(src)
    except SyntaxError as exc:
      errors.append(f"cell {i}: syntax error line {exc.lineno}: {exc.msg}")
  if SECRET.search(text):
    errors.append("a secret-like literal is present")
  if f"colab.research.google.com/github/{REPO}/blob/main/{path}" not in text:
    errors.append("Open-in-Colab badge for this path is missing or wrong")
  if "userdata.get(" not in text:
    errors.append("key must come from Colab Secrets (userdata.get)")
  if re.search(r"GEMINI_API_KEY\"?\]?\s*=\s*[\"'][^\"']+[\"']", text):
    errors.append("a literal value is assigned to GEMINI_API_KEY")
  return errors


def main():
  paths = sorted(glob.glob("notebooks/*.ipynb"))
  if not paths:
    print("no notebooks found")
    return 1
  bad = 0
  for p in paths:
    errs = check(p)
    print(("FAIL " if errs else "ok   ") + p)
    for e in errs:
      print("   -", e)
    bad += bool(errs)
  return 1 if bad else 0


if __name__ == "__main__":
  sys.exit(main())
