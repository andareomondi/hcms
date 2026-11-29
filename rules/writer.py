"""
Writes settings changes into rules/rules.py. Only the named section is replaced. Comments
elsewhere in the file are kept, inline comments on the section's own keys are kept, and the
new file must parse before anything is written. Writes are atomic (temp file, then replace).
"""
import ast
import json
import os
import re
import tempfile
from pathlib import Path

from . import current_section, reload_rules

RULES_PATH = Path(__file__).with_name("rules.py")


class RuleEditError(ValueError):
    pass


def _inline_comments(block_lines):
    found = {}
    for line in block_lines:
        match = re.match(r"""\s*["']([^"']+)["']\s*:.*?(#.*)$""", line)
        if match:
            found[match.group(1)] = match.group(2).rstrip()
    return found


def _fmt(value, indent=0, comments=None):
    """Writes a value as Python source, one key per line for dicts."""
    if isinstance(value, dict):
        if not value:
            return "{}"
        pad = " " * indent
        lines = ["{"]
        for key, item in value.items():
            line = f"{pad}    {json.dumps(key)}: {_fmt(item, indent + 4)},"
            if comments and key in comments:
                line += "  " + comments[key]
            lines.append(line)
        lines.append(f"{pad}}}")
        return "\n".join(lines)
    if isinstance(value, str):
        return json.dumps(value, ensure_ascii=False)
    if isinstance(value, (list, tuple)):
        return "[" + ", ".join(_fmt(item) for item in value) + "]"
    return repr(value)


def rewrite(text, section, value):
    """Returns the full rules.py text with one section replaced. Pure: touches no file."""
    tree = ast.parse(text)
    lines = text.splitlines(keepends=True)
    node = next((n for n in tree.body if isinstance(n, ast.Assign)
                 and any(isinstance(t, ast.Name) and t.id == section for t in n.targets)), None)
    if node is None:
        raise RuleEditError(f"{section} is not defined in rules.py")
    block = lines[node.lineno - 1:node.end_lineno]
    first = block[0]
    header = ""
    eq = first.find("=")
    if "#" in first[eq:]:
        header = "  " + first[first.index("#", eq):].rstrip()
    head, _, tail = _fmt(value, 0, _inline_comments(block[1:])).partition("\n")
    new_block = f"{section} = {head}{header}\n" + (tail + "\n" if tail else "")
    new_text = "".join(lines[:node.lineno - 1]) + new_block + "".join(lines[node.end_lineno:])
    ast.parse(new_text)
    return new_text


def _write_atomic(text):
    mode = RULES_PATH.stat().st_mode & 0o777
    fd, tmp = tempfile.mkstemp(dir=RULES_PATH.parent, prefix=".rules-", suffix=".tmp")
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        handle.write(text)
    os.chmod(tmp, mode)
    os.replace(tmp, RULES_PATH)


def apply(section, changes):
    """Saves validated changes to one section. Returns (before, after) for the audit log."""
    current = current_section(section)
    before = {key: current[key] for key in changes}
    merged = {**current, **changes}
    text = RULES_PATH.read_text(encoding="utf-8")
    _write_atomic(rewrite(text, section, merged))
    reload_rules()
    return before, dict(changes)
