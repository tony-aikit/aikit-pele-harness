# SPDX-License-Identifier: MIT
# Copyright (c) 2026 AI Kit LLC
"""Generic result-verification layer for an agent harness.

Task-agnostic: it reads only the task instruction text (never graders, tests or
reference files). It extracts the deliverable paths the instruction names, then,
before the agent is allowed to finish (and at a budget checkpoint), checks inside
the task container that each deliverable exists, is non-empty and, for archives
and office files, is a readable ZIP whose members include the file names the
instruction asks for. Gaps are returned as a short message the harness sends
back to the agent so it keeps working instead of stopping with nothing on disk.
"""
import json
import posixpath
import re

EXTS = "zip|md|pdf|xlsx|xls|docx|pptx|csv|json|py|ifc|txt|dxf|dwg|html|png|svg|yaml|yml"
PATH_RE = re.compile(r"(?<![\w/.-])((?:/|output/)[\w./-]*?\.(?:%s))\b" % EXTS)
NAME_RE = re.compile(r"`([\w.-]+\.(?:%s))`|\*\*`?([\w.-]+\.(?:%s))`?\*\*" % (EXTS, EXTS))
OUTDIR_RE = re.compile(r"under `?(/?[\w./-]*output/?)`?")
ZIPLIKE = (".zip", ".xlsx", ".docx", ".pptx")
# A readable office file is a ZIP that must also hold the standard OOXML parts.
# This catches a valid ZIP renamed to .xlsx/.docx/.pptx.
OOXML_PARTS = {
    ".xlsx": ("[Content_Types].xml", "xl/workbook.xml"),
    ".docx": ("[Content_Types].xml", "word/document.xml"),
    ".pptx": ("[Content_Types].xml", "ppt/presentation.xml"),
}


TASKDIR_RE = re.compile(
    r"\b(?:working in|workspace is|work in)\s+`?(/[\w./-]*[\w-])`?", re.I)


def _task_base(text: str, workdir: str) -> str:
  """Folder that relative `output/...` paths are relative to.

  Prefers the task folder the instruction names ("You are working in `/x/y`")
  when it sits inside the container workdir; otherwise the workdir itself.
  """
  wd = (workdir or "/").rstrip("/") or "/"
  for m in TASKDIR_RE.finditer(text):
    d = posixpath.normpath(m.group(1))
    if d == wd or d.startswith(wd.rstrip("/") + "/"):
      return d
  return wd


def spec_from_instruction(text: str, workdir: str) -> dict:
  """Returns {'files': [abs paths], 'dirs': [abs dirs], 'members': [names]}."""
  base = _task_base(text, workdir)
  abs_files, rel_files, dirs = [], [], []
  for p in PATH_RE.findall(text):
    p = p.rstrip(".")
    if "/output/" in "/" + p or p.startswith("output/"):
      (abs_files if p.startswith("/") else rel_files).append(p)
  # A relative `output/...` names the same deliverable as an absolute path that
  # ends with it (the instruction's "You are working in <task dir>" folder).
  # Resolve it there instead of against the container workdir, which can be a
  # parent such as /filesystem and would yield a spurious /filesystem/output/...
  for p in rel_files:
    if not any(a.endswith("/" + p) for a in abs_files):
      abs_files.append(posixpath.join(base, p))
  files = abs_files
  for d in OUTDIR_RE.findall(text):
    dirs.append((d if d.startswith("/") else posixpath.join(base, d)).rstrip("/") + "/")
  names = []
  for m in NAME_RE.finditer(text):
    n = m.group(1) or m.group(2)
    if re.search(r"\b(read|see|open|consult)\s+$", text[max(0, m.start() - 12):m.start()], re.I):
      continue  # an input the agent is told to read, not a deliverable
    if n and n not in names and not any(f.endswith("/" + n) for f in files):
      names.append(n)
  files = list(dict.fromkeys(files))
  if not files and not dirs and re.search(r"\boutput/", text):
    dirs = [posixpath.join(base, "output") + "/"]
  return {"files": files, "dirs": list(dict.fromkeys(dirs)), "members": names[:40]}


CHECK_PY = r'''
import json, os, sys, zipfile, xml.etree.ElementTree as ET
spec = json.loads(sys.argv[1]); out = {"files": {}, "dirs": {}}
ooxml = {
    ".xlsx": ("[Content_Types].xml", "xl/workbook.xml"),
    ".docx": ("[Content_Types].xml", "word/document.xml"),
    ".pptx": ("[Content_Types].xml", "ppt/presentation.xml"),
}
for f in spec["files"]:
    r = {"exists": os.path.isfile(f)}
    if r["exists"]:
        r["size"] = os.path.getsize(f)
        if f.endswith((".zip", ".xlsx", ".docx", ".pptx")):
            try:
                with zipfile.ZipFile(f) as z:
                    r["zip_ok"] = z.testzip() is None
                    names = z.namelist()
                    r["members"] = [os.path.basename(n) for n in names if not n.endswith("/")]
                    r["missing_parts"] = [
                        n for n in ooxml.get(os.path.splitext(f)[1].lower(), ())
                        if n not in names
                    ]
                    r["empty_members"] = [os.path.basename(i.filename) for i in z.infolist() if i.file_size == 0 and not i.filename.endswith("/")]
            except Exception as e:
                r["zip_ok"] = False; r["zip_error"] = str(e)[:200]
            if r.get("zip_ok") and f.endswith(tuple(ooxml)):
                try:
                    with zipfile.ZipFile(f) as z:
                        for name in ooxml.get(os.path.splitext(f)[1].lower(), ()):
                            if name in names:
                                ET.fromstring(z.read(name))
                    r["xml_ok"] = True
                except Exception as e:
                    r["xml_ok"] = False; r["xml_error"] = str(e)[:200]
    out["files"][f] = r
for d in spec["dirs"]:
    n = 0
    if os.path.isdir(d):
        for root, _, fs in os.walk(d):
            n += sum(1 for x in fs if os.path.getsize(os.path.join(root, x)) > 0)
    out["dirs"][d] = n
print(json.dumps(out))
'''


async def check(session, spec: dict) -> list[str]:
  """Runs the check in the task container; returns a list of gap strings."""
  cmd = "python3 -c %s %s 2>&1 || true" % (_q(CHECK_PY), _q(json.dumps(spec)))
  res = await session.exec(cmd, timeout_sec=60)
  try:
    data = json.loads(res["output"].strip().splitlines()[-1])
  except Exception:  # no python3 in the container: fall back to ls
    gaps = []
    for f in spec["files"]:
      r = await session.exec("test -s %s && echo OK || echo MISSING" % _q(f))
      if "OK" not in r["output"]:
        gaps.append(f"{f} is missing or empty")
    if not spec["files"]:
      for d in spec["dirs"]:
        r = await session.exec(
            "set -o pipefail; find %s -type f -size +0c -print 2>/dev/null"
            " | head -n 1" % _q(d)
        )
        found = r["output"].strip()
        if found:
          continue
        if r.get("exit_code", 0) != 0:
          gaps.append(f"`{d}` could not be inspected (find exit"
                      f" {r.get('exit_code')})")
        else:
          gaps.append(f"`{d}` holds no non-empty deliverable files")
    return gaps
  gaps = []
  for f, r in data["files"].items():
    if not r.get("exists"):
      gaps.append(f"`{f}` does not exist")
      continue
    if not r.get("size"):
      gaps.append(f"`{f}` is empty")
      continue
    if f.endswith(ZIPLIKE) and r.get("zip_ok") is False:
      gaps.append(f"`{f}` is not a readable ZIP ({r.get('zip_error', 'corrupt')})")
      continue
    if f.endswith(tuple(OOXML_PARTS)) and r.get("missing_parts"):
      gaps.append(
          f"`{f}` is missing standard Office parts: {', '.join(r['missing_parts'])}"
      )
      continue
    if f.endswith(tuple(OOXML_PARTS)) and r.get("xml_ok") is False:
      gaps.append(
          f"`{f}` has malformed XML: {r.get('xml_error', 'parse error')}"
      )
      continue
    if f.endswith(".zip") and "members" in r:
      want = [m for m in spec["members"] if not m.endswith(".zip")]
      missing = [m for m in want if m not in r["members"]]
      if missing and len(missing) < len(want) + 1:
        gaps.append(f"`{f}` lacks files the task names: {', '.join(missing[:12])}")
      if r.get("empty_members"):
        gaps.append(f"`{f}` holds empty files: {', '.join(r['empty_members'][:8])}")
  for d, n in data["dirs"].items():
    if spec["files"]:
      continue  # explicit files already checked
    if n == 0:
      gaps.append(f"`{d}` holds no non-empty deliverable files")
  return gaps


def gap_message(gaps: list[str], calls_left: int) -> str:
  return (
      "Result check before finishing: the deliverables the task asks for are not"
      " complete on disk.\n- " + "\n- ".join(gaps) +
      f"\nFix these now (you have about {calls_left} model calls left): write a"
      " complete version of every required file at the exact path, then verify"
      " with `ls -la` / `unzip -l`, and only then reply with your summary.")


def checkpoint_message(gaps: list[str], used: int, budget: int) -> str:
  return (
      f"Budget checkpoint: {used} of {budget} model calls used, and these"
      " deliverables are still missing:\n- " + "\n- ".join(gaps) +
      "\nWrite a first COMPLETE version of every required file now (imperfect is"
      " fine, partial credit counts), then improve it in place.")


def _q(s: str) -> str:
  return "'" + s.replace("'", "'\"'\"'") + "'"
