"""`apply_patch`: codex's envelope patch format, applied through the protocol.

The format is the one codex teaches its models, minus the pieces that need a
sandbox (`*** Move to:`): several hunks across several files land in one call,
which matters when each model turn costs tens of seconds. Files are read and
written through `session.read_file` / `session.write_file`, so the task image
needs no `patch` binary.

Sibling of codex: `codex-rs/core/src/tools/handlers/apply_patch{,_spec}.rs` and
the grammar in `codex-rs/core/assets/tools/apply_patch.lark`.
"""

from __future__ import annotations

import shlex
from dataclasses import dataclass, field

import taskbridge
from pydantic_ai import RunContext

from ..runtime import ToolRuntime

APPLY_PATCH_DESCRIPTION = (
    "Edit files with one patch. The patch must use this exact envelope:\n"
    "*** Begin Patch\n"
    "*** Update File: path/to/file\n"
    "@@\n"
    " unchanged context\n"
    "-removed line\n"
    "+added line\n"
    "*** Add File: path/to/new\n"
    "+first line\n"
    "*** Delete File: path/to/obsolete\n"
    "*** End Patch\n"
    "Every context, removed and added line needs its leading space, '-' or '+'. Several hunks and "
    "files may appear in one patch; each hunk applies from where the previous one ended."
)

BEGIN = "*** Begin Patch"
END = "*** End Patch"
ADD = "*** Add File: "
UPDATE = "*** Update File: "
DELETE = "*** Delete File: "
MOVE = "*** Move to: "
END_OF_FILE = "*** End of File"


class PatchError(ValueError):
    """Raised when a patch is malformed or does not apply."""


@dataclass
class Hunk:
    """One `@@` hunk: the lines to find and the lines to put in their place."""

    old: list[str] = field(default_factory=list)
    new: list[str] = field(default_factory=list)
    # Which `new` lines are unchanged context: those are taken from the file, so
    # a whitespace-drift match keeps the file's own indentation.
    new_is_context: list[bool] = field(default_factory=list)

    def preview(self) -> str:
        """Returns a one-line preview for error messages."""
        joined = "\n".join(self.old[:4])
        return joined if len(self.old) <= 4 else joined + "\n..."


@dataclass
class FileOp:
    """One file operation parsed out of a patch."""

    kind: str  # "add" | "update" | "delete"
    path: str
    content: list[str] = field(default_factory=list)
    hunks: list[Hunk] = field(default_factory=list)


def _directive(line: str) -> bool:
    return line.startswith("*** ")


def parse(patch: str) -> list[FileOp]:
    """Parses a patch envelope into file operations.

    Args:
      patch: The patch text, wrapped in `*** Begin Patch` / `*** End Patch`.

    Returns:
      The file operations in the order they appear.

    Raises:
      PatchError: If the envelope or a hunk is malformed.
    """
    lines = patch.strip("\n").splitlines()
    while lines and not lines[0].strip():
        lines.pop(0)
    if not lines or lines[0].strip() != BEGIN:
        raise PatchError(f"the patch must start with a line reading exactly '{BEGIN}'")
    if lines[-1].strip() != END:
        raise PatchError(f"the patch must end with a line reading exactly '{END}'")

    ops: list[FileOp] = []
    body = lines[1:-1]
    index = 0
    while index < len(body):
        line = body[index]
        if not line.strip():
            index += 1
            continue
        if line.startswith(ADD):
            path = line[len(ADD) :].strip()
            content, index = _read_body(body, index + 1)
            lines_out = []
            for entry in content:
                if entry.startswith("+") or not entry.strip():
                    lines_out.append(entry[1:] if entry.startswith("+") else "")
                else:
                    raise PatchError(
                        f"every line of an added file needs a leading '+': {entry!r}"
                    )
            ops.append(FileOp("add", path, content=lines_out))
            continue
        if line.startswith(DELETE):
            ops.append(FileOp("delete", line[len(DELETE) :].strip()))
            index += 1
            continue
        if line.startswith(UPDATE):
            path = line[len(UPDATE) :].strip()
            content, index = _read_body(body, index + 1)
            ops.append(FileOp("update", path, hunks=_parse_hunks(content)))
            continue
        if line.startswith(MOVE):
            raise PatchError("'*** Move to:' is not supported; add the file and delete the old one")
        if line.strip() == END_OF_FILE:
            index += 1
            continue
        raise PatchError(f"unexpected line in patch: {line!r}")
    if not ops:
        raise PatchError("the patch contains no file operations")
    return ops


def _read_body(body: list[str], index: int) -> tuple[list[str], int]:
    """Collects lines up to the next `*** ` directive."""
    collected: list[str] = []
    while index < len(body) and not _directive(body[index]):
        collected.append(body[index])
        index += 1
    return collected, index


def _parse_hunks(content: list[str]) -> list[Hunk]:
    """Splits an update body into hunks."""
    hunks: list[Hunk] = []
    current: Hunk | None = None
    for line in content:
        if line.startswith("@@"):
            current = Hunk()
            hunks.append(current)
            continue
        if current is None:
            current = Hunk()
            hunks.append(current)
        if line.startswith("+"):
            current.new.append(line[1:])
            current.new_is_context.append(False)
        elif line.startswith("-"):
            current.old.append(line[1:])
        elif line.startswith(" "):
            current.old.append(line[1:])
            current.new.append(line[1:])
            current.new_is_context.append(True)
        elif not line.strip():
            current.old.append("")
            current.new.append("")
            current.new_is_context.append(True)
        else:
            raise PatchError(
                f"a hunk line must start with ' ', '+' or '-': {line!r}"
            )
    hunks = [hunk for hunk in hunks if hunk.old or hunk.new]
    if not hunks:
        raise PatchError("the update contains no hunks")
    return hunks


def _find(lines: list[str], block: list[str], start: int) -> int:
    """Finds `block` in `lines` at or after `start`, tolerating whitespace drift."""
    if not block:
        return start
    size = len(block)
    for index in range(start, len(lines) - size + 1):
        if lines[index : index + size] == block:
            return index
    stripped = [line.strip() for line in block]
    for index in range(start, len(lines) - size + 1):
        if [line.strip() for line in lines[index : index + size]] == stripped:
            return index
    return -1


def _split(text: str) -> tuple[list[str], bool, bool]:
    """Splits text into lines, remembering the newline style.

    Returns:
      `(lines, ends_with_newline, uses_crlf)`.
    """
    if not text:
        return [], True, False
    crlf = "\r\n" in text
    normalised = text.replace("\r\n", "\n") if crlf else text
    lines = normalised.split("\n")
    trailing = normalised.endswith("\n")
    if trailing:
        lines = lines[:-1]
    return lines, trailing, crlf


def _join(lines: list[str], trailing_newline: bool, crlf: bool = False) -> str:
    """Inverse of `_split`."""
    if not lines:
        return ""
    newline = "\r\n" if crlf else "\n"
    return newline.join(lines) + (newline if trailing_newline else "")


def apply_ops(files: dict[str, str | None], ops: list[FileOp]) -> tuple[dict[str, str | None], list[str]]:
    """Applies parsed operations to an in-memory map of file contents.

    Args:
      files: Current contents, `None` for a file that does not exist.
      ops: Parsed operations, applied in order.

    Returns:
      The updated map and a per-operation summary.

    Raises:
      PatchError: If an operation cannot be applied.
    """
    result = dict(files)
    summary: list[str] = []
    for op in ops:
        if op.kind == "add":
            if result.get(op.path) is not None:
                raise PatchError(f"cannot add {op.path}: the file already exists")
            result[op.path] = _join(op.content, True)
            summary.append(f"added {op.path} ({len(op.content)} lines)")
            continue
        if op.kind == "delete":
            if result.get(op.path) is None:
                raise PatchError(f"cannot delete {op.path}: the file does not exist")
            result[op.path] = None
            summary.append(f"deleted {op.path}")
            continue
        current = result.get(op.path)
        if current is None:
            raise PatchError(f"cannot update {op.path}: the file does not exist")
        lines, trailing, crlf = _split(current)
        cursor = 0
        for hunk in op.hunks:
            index = _find(lines, hunk.old, cursor)
            if index < 0:
                raise PatchError(
                    f"cannot find the context in {op.path} for this hunk:\n{hunk.preview()}"
                )
            matched = lines[index : index + len(hunk.old)]
            replacement: list[str] = []
            context_seen = 0
            for position, line in enumerate(hunk.new):
                is_context = (
                    hunk.new_is_context[position]
                    if position < len(hunk.new_is_context)
                    else False
                )
                if is_context and context_seen < len(matched):
                    replacement.append(matched[context_seen])
                    context_seen += 1
                else:
                    replacement.append(line)
            lines[index : index + len(hunk.old)] = replacement
            cursor = index + len(replacement)
        result[op.path] = _join(lines, trailing, crlf)
        summary.append(f"updated {op.path} ({len(op.hunks)} hunk(s))")
    return result, summary


async def apply_patch(ctx: RunContext[ToolRuntime], patch: str) -> str:
    """Apply an envelope patch across one or more files."""
    rt = ctx.deps
    try:
        ops = parse(patch)
    except PatchError as exc:
        return f"error: {exc}"

    files: dict[str, str | None] = {}
    for op in ops:
        if op.kind == "add":
            files.setdefault(op.path, None)
            continue
        try:
            data = await rt.session.read_file(op.path)
        except taskbridge.Cancelled:
            raise
        except taskbridge.TaskError:
            files[op.path] = None
            continue
        try:
            files[op.path] = data.decode("utf-8")
        except UnicodeDecodeError:
            return f"error: {op.path} is not UTF-8 text; use bash to edit it"

    try:
        updated, summary = apply_ops(files, ops)
    except PatchError as exc:
        return f"error: {exc}"

    try:
        for path, content in updated.items():
            if content is None:
                if files.get(path) is not None:
                    await rt.session.exec(f"rm -f -- {shlex.quote(path)}", 30)
                continue
            if files.get(path) != content:
                await rt.session.write_file(path, content)
    except taskbridge.Cancelled:
        raise
    except taskbridge.TaskError as exc:
        return f"error: writing the patched files failed: {exc}"
    return "patched: " + "; ".join(summary)
