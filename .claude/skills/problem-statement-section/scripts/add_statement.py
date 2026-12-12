#!/usr/bin/env python3
"""Copy a problem's statement verbatim from statements.json into a "## Statement" section of its README.

For each problem it writes a "## Statement" section in <root>/cost_data/<Problem>/README.md: one line naming the
source, then the exact statement text. The section is then formatted like the IDE's markdown reformat (lines wrapped
at 120 characters, blank lines around lists and code blocks, list continuation lines indented); only whitespace
changes, never a word.

The README section goes before the first "## " heading (after the title and intro), or replaces an existing
"## Statement" section, so running it again after a statement changes just refreshes the copies.

Usage (from the repo root):
  python .claude/skills/problem-statement-section/scripts/add_statement.py SendMore [StripPacking ...]
  python .claude/skills/problem-statement-section/scripts/add_statement.py --root data_minizinc/induscp SendMore
  python .claude/skills/problem-statement-section/scripts/add_statement.py --check SendMore   # verify only
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

SECTION_HEADING = "## Statement"
WRAP_WIDTH = 120
LIST_ITEM = re.compile(r"^(\s*)([-*+]|\d+[.)])\s+")


def load_statements(root: Path) -> dict[str, str]:
    items = json.loads((root / "statements.json").read_text(encoding="utf-8"))
    return {item["name"]: item.get("problem", "") for item in items}


def readme_section(root: Path, name: str, text: str) -> str:
    source = (root / "statements.json").as_posix()
    body = (f"The exact `{name}` problem statement given to the LLM, from `{source}` (../../statements.json from this file):\n\n"
            + text.rstrip("\n"))
    return f"{SECTION_HEADING}\n\n" + format_markdown(body) + "\n\n"


def _tokens(text: str) -> list[str]:
    """Split on spaces, keeping each `inline code` span (spaces included) inside one token."""
    tokens, current, in_code, previous = [], "", False, ""
    for char in text:
        if char == "`" and previous != "\\":  # an escaped \` is a literal backtick, not a code span
            in_code = not in_code
        if char == " " and not in_code:
            if current:
                tokens.append(current)
            current = ""
        else:
            current += char
        previous = char
    if current:
        tokens.append(current)
    if in_code:  # unclosed code span: treat the line as plain words
        return text.split()
    return tokens


def _wrap(text: str, first_prefix: str, prefix: str, width: int) -> list[str]:
    """Greedy wrap of one source line; never breaks inside a word or an inline code span."""
    lines, current, has_words = [], first_prefix, False
    for token in _tokens(text):
        if has_words and len(current) + 1 + len(token) > width:
            lines.append(current)
            current = prefix + token
        else:
            current = current + (" " if has_words else "") + token
        has_words = True
    lines.append(current)
    return lines


def format_markdown(text: str, width: int = WRAP_WIDTH) -> str:
    """Reformat markdown like the IDE does: wrap long lines, blank lines around lists and code blocks,
    and indent the continuation lines of a list item. Headings, tables and code blocks are left as they are."""
    out: list[str] = []
    in_fence = after_fence = False
    list_indent = None  # indent of the current list item's continuation lines, None outside a list
    for line in text.split("\n"):
        stripped = line.strip()
        if stripped.startswith("```"):
            if not in_fence and out and out[-1].strip():
                out.append("")
            out.append(line)
            in_fence = not in_fence
            after_fence = not in_fence
            list_indent = None
            continue
        if in_fence:
            out.append(line)
            continue
        if after_fence and stripped:
            out.append("")
        after_fence = False
        if not stripped:
            out.append("")
            list_indent = None
            continue
        item = LIST_ITEM.match(line)
        if item:
            if list_indent is None and out and out[-1].strip():
                out.append("")
            list_indent = " " * item.end()
            out.extend(_wrap(line[item.end():], line[:item.end()], list_indent, width))
        elif list_indent is not None:
            # a line right after a list item, with no blank line, belongs to that item
            out.extend(_wrap(stripped, list_indent, list_indent, width))
        elif stripped.startswith(("#", "|")):
            out.append(line)
        else:
            lead = line[:len(line) - len(line.lstrip())]
            out.extend(_wrap(stripped, lead, lead, width))
    return "\n".join(out)


def _words(text: str) -> list[str]:
    return text.split()


def find_section(readme: str) -> tuple[int, int] | None:
    """Span of an existing '## Statement' section, up to the next level-2 heading outside it (or end of file)."""
    match = re.search(rf"^{re.escape(SECTION_HEADING)}[ \t]*$", readme, flags=re.MULTILINE)
    if not match:
        return None
    # The statement text itself may contain '**Heading:**' lines but no '## ' lines from the README,
    # so the next level-2 heading ends the section.
    nxt = re.search(r"^## ", readme[match.end():], flags=re.MULTILINE)
    end = match.end() + nxt.start() if nxt else len(readme)
    return match.start(), end


def updated_readme(readme: str, section: str) -> str:
    span = find_section(readme)
    if span:
        start, end = span
        tail = readme[end:]
        return readme[:start] + (section if tail else section.rstrip("\n") + "\n") + tail
    first = re.search(r"^## ", readme, flags=re.MULTILINE)
    if first:
        return readme[:first.start()] + section + readme[first.start():]
    return readme.rstrip("\n") + "\n\n" + section.rstrip("\n") + "\n"


def check(root: Path, name: str, problem_dir: Path, text: str) -> list[str]:
    """Return a list of problems; empty means the README section has exactly the statement's words, in order.
    Only whitespace (line wrapping, indentation, blank lines) may differ, so a manual IDE reformat still passes."""
    errors = []
    readme = problem_dir / "README.md"
    content = readme.read_text(encoding="utf-8") if readme.exists() else ""
    span = find_section(content)
    if not span:
        errors.append("README.md has no '## Statement' section")
    elif _words(content[span[0]:span[1]]) != _words(readme_section(root, name, text)):
        errors.append("README.md '## Statement' section differs from statements.json")
    return errors


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("problems", nargs="+", help="Problem names as in statements.json (case-sensitive)")
    parser.add_argument("--root", default="data/induscp",
                        help="Dataset folder holding statements.json and cost_data/ (default: data/induscp)")
    parser.add_argument("--check", action="store_true", help="Only verify the copies; write nothing")
    args = parser.parse_args()

    root = Path(args.root)
    statements = load_statements(root)
    failed = False
    for name in args.problems:
        if name not in statements:
            close = [n for n in statements if n.lower() == name.lower()]
            hint = f" (did you mean {close[0]}?)" if close else ""
            print(f"[skip] {name}: not in {root / 'statements.json'}{hint}")
            failed = True
            continue
        text = statements[name]
        problem_dir = root / "cost_data" / name
        if not problem_dir.is_dir():
            print(f"[skip] {name}: folder {problem_dir} does not exist")
            failed = True
            continue
        if not args.check:
            readme = problem_dir / "README.md"
            old = readme.read_text(encoding="utf-8") if readme.exists() else f"# Problem {name}\n"
            readme.write_text(updated_readme(old, readme_section(root, name, text)), encoding="utf-8")
        errors = check(root, name, problem_dir, text)
        if errors:
            failed = True
            print(f"[fail] {name}: " + "; ".join(errors))
        else:
            print(f"[ok]   {name}: README.md '## Statement' matches {root / 'statements.json'} word for word")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
