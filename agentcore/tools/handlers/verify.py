"""Structural check of a deliverable, run inside the task container.

The model cannot tell a broken deliverable from a good one by looking at its own
success message, so this runs the container's own libraries against the file and
reports what is actually in it: zip entries, DOCX headings and word count, XLSX
sheets, IFC schema and product count, PDF pages.

Sibling of codex: none; codex never grades the artifacts it writes. This is the
PLE analogue of `codex-rs/core/src/user_verification`.
"""

from __future__ import annotations

import shlex

import taskbridge
from pydantic_ai import RunContext

from ...truncation import clip_middle
from ..runtime import ToolRuntime

VERIFY_DESCRIPTION = (
    "Inspect a deliverable you wrote and report what is actually inside it: size, type, zip entries, "
    "DOCX headings and word count, XLSX sheets and dimensions, IFC schema and product count, PDF "
    "pages, or a text preview. Use it on every required path before you finish."
)

SCRIPT_PATH = "/tmp/.agentple_verify.py"

_SCRIPT = '''"""Reports what a deliverable file actually contains. Written by the harness."""
import json
import os
import sys
import zipfile


def describe(path):
    out = {"path": path}
    if not os.path.exists(path):
        out["exists"] = False
        return out
    size = os.path.getsize(path)
    out["exists"] = True
    out["bytes"] = size
    if size == 0:
        out["empty"] = True
        return out
    ext = os.path.splitext(path)[1].lower()
    try:
        if ext == ".zip":
            with zipfile.ZipFile(path) as archive:
                names = archive.namelist()
                out["zip_entries"] = len(names)
                out["zip_ok"] = archive.testzip() is None
                out["first_entries"] = names[:25]
        elif ext == ".docx":
            from docx import Document

            document = Document(path)
            paras = [p.text.strip() for p in document.paragraphs if p.text.strip()]
            out["paragraphs"] = len(paras)
            out["words"] = sum(len(p.split()) for p in paras)
            out["tables"] = len(document.tables)
            out["headings"] = [
                p.text.strip()
                for p in document.paragraphs
                if p.style.name.lower().startswith("heading") and p.text.strip()
            ][:20]
            out["preview"] = paras[:10]
        elif ext in (".xlsx", ".xlsm"):
            import openpyxl

            book = openpyxl.load_workbook(path, read_only=True, data_only=True)
            out["sheets"] = [
                [sheet.title, sheet.max_row, sheet.max_column] for sheet in book.worksheets
            ][:12]
        elif ext == ".ifc":
            import ifcopenshell

            model = ifcopenshell.open(path)
            out["schema"] = model.schema
            out["products"] = len(model.by_type("IfcProduct"))
            out["property_sets"] = len(model.by_type("IfcPropertySet"))
        elif ext == ".pdf":
            import pdfplumber

            with pdfplumber.open(path) as pdf:
                out["pages"] = len(pdf.pages)
                first = pdf.pages[0].extract_text() or ""
                out["first_page_chars"] = len(first)
        elif ext == ".json":
            with open(path, "r", errors="replace") as handle:
                data = json.load(handle)
            out["json_type"] = type(data).__name__
            out["json_keys"] = sorted(data)[:20] if isinstance(data, dict) else len(data)
        else:
            with open(path, "r", errors="replace") as handle:
                text = handle.read(4000)
            out["lines_sample"] = text.count("\\n")
            out["preview"] = text[:1500]
    except Exception as exc:
        out["error"] = f"{type(exc).__name__}: {exc}"
    return out


for argument in sys.argv[1:]:
    print(json.dumps(describe(argument), ensure_ascii=False, default=str))
'''


async def _install(rt: ToolRuntime) -> str | None:
    """Writes the inspector into the container once; returns an error or None."""
    if rt.notes.get("verify_installed"):
        return None
    try:
        await rt.session.write_file(SCRIPT_PATH, _SCRIPT)
    except taskbridge.Cancelled:
        raise
    except taskbridge.TaskError as exc:
        return f"error: could not install the inspector: {exc}"
    rt.notes["verify_installed"] = True
    return None


async def verify_deliverable(
    ctx: RunContext[ToolRuntime],
    paths: list[str] | None = None,
) -> str:
    """Report what each deliverable actually contains."""
    rt = ctx.deps
    wanted = [str(path) for path in (paths or []) if str(path).strip()]
    if not wanted:
        wanted = list(rt.stages.deliverables)
    if not wanted:
        return "error: give at least one path to verify"

    failure = await _install(rt)
    if failure:
        return failure

    command = (
        f"python3 {SCRIPT_PATH} " + " ".join(shlex.quote(path) for path in wanted)
    )
    try:
        result = await rt.session.exec(command, rt.clamp_timeout(120))
    except taskbridge.Cancelled:
        raise
    except taskbridge.TaskError as exc:
        return f"error: {exc}"
    output = (result.get("output") or "").strip()
    if result.get("exit_code"):
        return clip_middle(
            f"exit_code={result.get('exit_code')}\n{output}", rt.cfg.TOOL_OUTPUT_CHARS
        )
    return rt.note(clip_middle(output, rt.cfg.TOOL_OUTPUT_CHARS))
