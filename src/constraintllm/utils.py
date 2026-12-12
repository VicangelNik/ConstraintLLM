from __future__ import annotations

import json
import re
from pathlib import Path


def ensure_dir(path: Path) -> None:
    """Ensure that a directory exists."""
    path.mkdir(parents=True, exist_ok=True)


def extract_python_code(markdown_text: str | None) -> str | None:
    """Extract Python code from a Markdown code block."""
    if not markdown_text:
        return None
    match = re.search(r"```(?:python)?\s*(.*?)```", markdown_text, re.DOTALL | re.IGNORECASE)
    if match:
        return match.group(1).strip()
    if "from pycsp3 import *" in markdown_text:
        return markdown_text.strip()
    return None


def extract_minizinc_code(markdown_text: str | None) -> str | None:
    """Extract MiniZinc code from a Markdown code block."""
    if not markdown_text:
        return None
    match = re.search(r"```(?:minizinc|mzn)\s*(.*?)```", markdown_text, re.DOTALL | re.IGNORECASE)
    if match:
        return match.group(1).strip()
    for block in re.findall(r"```[a-zA-Z]*\s*(.*?)```", markdown_text, re.DOTALL):
        if re.search(r"\bsolve\b", block):
            return block.strip()
    return None


def dump_json(data, output_path: Path) -> None:
    """Write data to a JSON file."""
    ensure_dir(output_path.parent)
    with output_path.open("w", encoding="utf-8") as file_obj:
        json.dump(data, file_obj, indent=2, ensure_ascii=False)


def sanitize_name(name: str) -> str:
    """Replace special characters in a file name."""
    return re.sub(r"[^a-zA-Z0-9._-]+", "_", name)


def collect_case_pairs(problem_dir: Path, max_cases: int,
                       patterns: tuple[str, ...] = ("*.json",)) -> list[tuple[Path, Path | None]]:
    """Collect input/output file pairs for a problem; `patterns` are the globs of the input files."""
    pairs: list[tuple[Path, Path | None]] = []
    inputs = {path for pattern in patterns for path in problem_dir.glob(pattern)}
    for input_path in sorted(inputs, key=lambda item: item.stem):
        output_path = problem_dir / f"{input_path.stem}.out"
        pairs.append((input_path, output_path if output_path.exists() else None))
    if max_cases > 0:
        return pairs[:max_cases]
    return pairs
