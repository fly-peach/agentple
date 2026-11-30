"""Check what a deliverable actually is, and whether a script actually runs.

The model cannot tell a working deliverable from a broken one by looking at its
own success message: in dev runs it wrote a `solution.py` that raised
`ModuleNotFoundError` the moment the grader ran it, then reported success. So the
harness inspects the file itself, and for a script it executes it the way the
grader will — in a scratch directory, with a timeout — and quotes the failure.

One script is installed into the task container once and reused:

    python3 /tmp/.agentple_check.py [--run] PATH...

It prints one JSON object per path. Failures are classified so the phase note can
say `FAILED: <reason>` instead of leaving the model to guess.

Sibling of codex: `codex-rs/core/src/user_verification` (pointing verification at
what was actually produced) rather than any single handler.
"""

from __future__ import annotations

import json
from typing import Any

import taskbridge

SCRIPT_PATH = "/tmp/.agentple_check.py"

_SCRIPT = r'''"""Inspect deliverable files, and optionally run a script deliverable."""
import json
import os
import subprocess
import sys
import tempfile
import traceback

RUN = "--run" in sys.argv[1:]
RAW = sys.argv[1:]
SCRIPTS = [RAW[i + 1] for i, a in enumerate(RAW[:-1]) if a == "--selfcheck"]
SKIP = set(SCRIPTS)
PATHS = [a for a in RAW if not a.startswith("--") and a not in SKIP]
RUN_TIMEOUT = int(os.environ.get("AGENTPLE_CHECK_TIMEOUT", "90"))
STDERR_CHARS = 900


TEXT_MEMBERS = (".csv", ".json", ".md", ".txt")
MAX_SUMMARY_MEMBERS = 8


def member_summary(archive, names):
    """Columns and row counts for the readable members of an archive."""
    import csv
    import io
    import json

    summary = []
    data_members = [n for n in names if n.lower().endswith((".csv", ".json"))]
    for name in data_members[:MAX_SUMMARY_MEMBERS]:
        entry = {"name": name}
        try:
            raw = archive.read(name).decode("utf-8", "replace")
        except Exception as exc:
            entry["error"] = f"{type(exc).__name__}: {exc}"
            summary.append(entry)
            continue
        try:
            if name.lower().endswith(".json"):
                data = json.loads(raw)
                entry["json_type"] = type(data).__name__
                if isinstance(data, dict):
                    entry["keys"] = sorted(data)[:12]
                elif isinstance(data, list):
                    entry["items"] = len(data)
                entry["data_rows"] = 1 if data else 0
            elif name.lower().endswith(".csv"):
                rows = list(csv.reader(io.StringIO(raw)))
                entry["data_rows"] = max(0, len(rows) - 1)
                entry["columns"] = rows[0][:20] if rows else []
                if len(entry["columns"]) < 2:
                    entry["note"] = "fewer than two columns: is the delimiter right?"
            else:
                entry["lines"] = raw.count("\n")
                entry["data_rows"] = 0 if not raw.strip() else 1
        except Exception as exc:
            entry["error"] = f"{type(exc).__name__}: {exc}"
        summary.append(entry)
    return summary


def run_scripts(paths):
    """Runs each path the agent wrote for itself, returning exit code and tail."""
    import os
    import subprocess
    import sys
    import tempfile

    results = []
    for path in paths:
        if not os.path.exists(path):
            continue
        scratch = tempfile.mkdtemp(prefix="agentple-selfcheck-")
        try:
            completed = subprocess.run(
                [sys.executable, path],
                cwd=os.path.dirname(path) or scratch,
                capture_output=True,
                text=True,
                timeout=RUN_TIMEOUT,
            )
        except subprocess.TimeoutExpired:
            results.append({"path": path, "ok": False, "error": f"timed out after {RUN_TIMEOUT} s"})
            continue
        except Exception as exc:
            results.append({"path": path, "ok": False, "error": f"{type(exc).__name__}: {exc}"})
            continue
        tail = (completed.stdout or "") + (completed.stderr or "")
        results.append({
            "path": path,
            "ok": completed.returncode == 0,
            "exit_code": completed.returncode,
            "tail": tail.strip()[-STDERR_CHARS:],
        })
    return results


def describe(path):
    out = {"path": path, "verdict": "ok"}
    if not os.path.exists(path):
        out["verdict"] = "MISSING"
        out["exists"] = False
        return out
    out["exists"] = True
    out["bytes"] = os.path.getsize(path)
    if out["bytes"] == 0:
        out["verdict"] = "FAILED: the file is empty"
        return out
    ext = os.path.splitext(path)[1].lower()
    try:
        if ext == ".zip":
            import zipfile

            with zipfile.ZipFile(path) as archive:
                names = archive.namelist()
                out["zip_entries"] = len(names)
                out["zip_ok"] = archive.testzip() is None
                out["first_entries"] = names[:25]
                out["members"] = member_summary(archive, names)
                if not names:
                    out["verdict"] = "FAILED: the archive has no entries"
                elif not out["zip_ok"]:
                    out["verdict"] = "FAILED: the archive is corrupt"
                else:
                    tables = [m for m in out["members"] if m["name"].lower().endswith((".csv", ".json"))]
                    if tables and all(m.get("data_rows") == 0 for m in tables):
                        out["verdict"] = "SUSPECT: every table in the archive is empty"
        elif ext == ".docx":
            try:
                from docx import Document
            except ImportError as exc:
                out["inspection"] = "unavailable: " + str(exc)
                return out

            document = Document(path)
            paras = [p.text.strip() for p in document.paragraphs if p.text.strip()]
            words = sum(len(p.split()) for p in paras)
            out["paragraphs"] = len(paras)
            out["words"] = words
            out["tables"] = len(document.tables)
            out["headings"] = [
                p.text.strip()
                for p in document.paragraphs
                if p.style.name.lower().startswith("heading") and p.text.strip()
            ][:20]
            out["preview"] = paras[:10]
            if words < 120:
                out["verdict"] = f"SUSPECT: only {words} words of body text"
        elif ext in (".xlsx", ".xlsm"):
            try:
                import openpyxl
            except ImportError as exc:
                out["inspection"] = "unavailable: " + str(exc)
                return out

            book = openpyxl.load_workbook(path, read_only=True, data_only=True)
            out["sheets"] = [
                [sheet.title, sheet.max_row, sheet.max_column] for sheet in book.worksheets
            ][:12]
            if not out["sheets"]:
                out["verdict"] = "FAILED: the workbook has no sheets"
        elif ext == ".ifc":
            try:
                import ifcopenshell
            except ImportError as exc:
                out["inspection"] = "unavailable: " + str(exc)
                return out

            model = ifcopenshell.open(path)
            out["schema"] = model.schema
            out["products"] = len(model.by_type("IfcProduct"))
            out["property_sets"] = len(model.by_type("IfcPropertySet"))
            structure = {
                name: len(model.by_type(name))
                for name in ("IfcProject", "IfcSite", "IfcBuilding", "IfcBuildingStorey")
            }
            out["structure"] = structure
            if not out["products"]:
                out["verdict"] = "FAILED: the model has no IfcProduct"
            else:
                missing = [name for name, count in structure.items() if not count]
                if missing:
                    out["verdict"] = (
                        "FAILED: the model has no " + ", ".join(missing)
                        + " (a spatial structure is required)"
                    )
        elif ext == ".pdf":
            try:
                import pdfplumber
            except ImportError as exc:
                out["inspection"] = "unavailable: " + str(exc)
                return out

            with pdfplumber.open(path) as pdf:
                out["pages"] = len(pdf.pages)
                first = pdf.pages[0].extract_text() or ""
                out["first_page_chars"] = len(first)
            if not out.get("pages"):
                out["verdict"] = "FAILED: the PDF has no pages"
        elif ext == ".json":
            with open(path, "r", errors="replace") as handle:
                data = json.load(handle)
            out["json_type"] = type(data).__name__
            out["json_keys"] = sorted(data)[:20] if isinstance(data, dict) else len(data)
        else:
            with open(path, "r", errors="replace") as handle:
                text = handle.read(4000)
            out["lines_sample"] = text.count("\n")
            out["preview"] = text[:1500]
    except Exception as exc:
        out["verdict"] = f"FAILED to read: {type(exc).__name__}: {exc}"
        return out

    if RUN and ext == ".py":
        out["run"] = run_script(path)
        if not out["run"].get("ok"):
            out["verdict"] = "FAILED when run: " + out["run"].get("error", "unknown error")
        elif out["run"].get("produced"):
            out["verdict"] = "ok (script ran and wrote " + ", ".join(out["run"]["produced"]) + ")"
        else:
            out["verdict"] = "SUSPECT: the script ran but wrote no file"
    return out


def run_script(path):
    """Runs a script the way a grader would: scratch cwd, an output argument, a timeout."""
    import py_compile

    try:
        py_compile.compile(path, doraise=True)
    except Exception as exc:
        return {"ok": False, "stage": "compile", "error": type(exc).__name__ + ": " + str(exc)[:400]}

    scratch = tempfile.mkdtemp(prefix="agentple-run-")
    suffix = ".ifc" if "ifc" in os.path.basename(path).lower() else ".out"
    output = os.path.join(scratch, "out" + suffix)
    try:
        completed = subprocess.run(
            [sys.executable, path, output],
            cwd=scratch,
            capture_output=True,
            text=True,
            timeout=RUN_TIMEOUT,
        )
    except subprocess.TimeoutExpired:
        return {"ok": False, "stage": "run", "error": f"timed out after {RUN_TIMEOUT} s"}
    except Exception as exc:
        return {"ok": False, "stage": "run", "error": type(exc).__name__ + ": " + str(exc)[:400]}
    produced = sorted(
        name
        for name in os.listdir(scratch)
        if os.path.getsize(os.path.join(scratch, name)) > 0
    )
    result = {
        "ok": completed.returncode == 0,
        "exit_code": completed.returncode,
        "scratch": scratch,
        "produced": produced[:10],
    }
    if completed.returncode != 0:
        tail = (completed.stderr or completed.stdout or "").strip()
        result["error"] = tail[-STDERR_CHARS:]
    return result


for argument in PATHS:
    try:
        print(json.dumps(describe(argument), ensure_ascii=False, default=str))
    except Exception:
        print(json.dumps({"path": argument, "verdict": "FAILED to inspect", "error": traceback.format_exc()[-STDERR_CHARS:]}))

if SCRIPTS:
    for script_result in run_scripts(SCRIPTS):
        script_result["kind"] = "selfcheck-script"
        print(json.dumps(script_result, ensure_ascii=False, default=str))
'''


async def install(session: Any, runtime: Any) -> str | None:
    """Writes the checker into the task container once; returns an error or None."""
    if runtime.notes.get("check_installed"):
        return None
    try:
        await session.write_file(SCRIPT_PATH, _SCRIPT)
    except taskbridge.Cancelled:
        raise
    except taskbridge.TaskError as exc:
        return f"error: could not install the checker: {exc}"
    runtime.notes["check_installed"] = True
    return None


def command(
    paths: list[str],
    run_python: bool,
    timeout_sec: int,
    selfcheck_paths: list[str] | None = None,
) -> str:
    """Builds the shell command that inspects `paths` and runs self-check scripts."""
    quoted = " ".join(_quote(path) for path in paths)
    flag = "--run " if run_python else ""
    scripts = "".join(
        f"--selfcheck {_quote(path)} " for path in (selfcheck_paths or [])
    )
    return (
        f"AGENTPLE_CHECK_TIMEOUT={int(timeout_sec)} python3 {SCRIPT_PATH} "
        f"{flag}{scripts}{quoted}"
    )


def _quote(text: str) -> str:
    import shlex

    return shlex.quote(text)


def parse(output: str) -> list[dict[str, Any]]:
    """Parses the checker's JSON lines, skipping anything unreadable."""
    results: list[dict[str, Any]] = []
    for line in (output or "").splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            results.append(json.loads(line))
        except ValueError:
            continue
    return results


SELFCHECK_NAME = ".selfcheck.py"


def selfcheck_candidates(workdir: str, paths: list[str]) -> list[str]:
    """Paths where the agent may have written its own constraint checker."""
    import os

    candidates: list[str] = []
    for folder in [workdir, os.path.join(workdir, "output")]:
        candidates.append(os.path.join(folder, SELFCHECK_NAME))
    for path in paths:
        candidates.append(os.path.join(os.path.dirname(path) or workdir, SELFCHECK_NAME))
    seen: list[str] = []
    for candidate in candidates:
        if candidate not in seen:
            seen.append(candidate)
    return seen


def failures(results: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The results that are not simply ok."""
    return [result for result in results if result.get("verdict", "ok") != "ok"]


def verdict_lines(results: list[dict[str, Any]], limit: int = 4) -> list[str]:
    """Renders at most `limit` one-line verdicts for the phase note."""
    import os

    lines: list[str] = []
    for result in results[:limit]:
        if result.get("kind") == "selfcheck-script":
            state = "PASS" if result.get("ok") else "FAIL"
            tail = str(result.get("tail") or "").replace("\n", " | ")[-220:]
            lines.append(f"selfcheck script: {state} (exit {result.get('exit_code')}) {tail}".strip())
            continue
        name = os.path.basename(result.get("path", "?"))
        verdict = str(result.get("verdict", "ok"))
        if len(verdict) > 300:
            verdict = verdict[:300] + "..."
        lines.append(f"{name}: {verdict}")
    return lines


async def run(
    session: Any,
    runtime: Any,
    paths: list[str],
    run_python: bool,
    timeout_sec: int = 90,
    selfcheck_paths: list[str] | None = None,
) -> tuple[list[dict[str, Any]], str | None]:
    """Inspects `paths` and runs the agent's own self-check scripts."""
    if not paths and not selfcheck_paths:
        return [], None
    failure = await install(session, runtime)
    if failure:
        return [], failure
    try:
        result = await session.exec(
            command(paths, run_python, timeout_sec, selfcheck_paths),
            runtime.clamp_timeout(timeout_sec + 30),
        )
    except taskbridge.Cancelled:
        raise
    except Exception as exc:  # noqa: BLE001 - a check must never break the run
        return [], f"error: {type(exc).__name__}: {exc}"
    results = parse(result.get("output") or "")
    if not results:
        return [], "error: the checker produced no result"
    return results, None
