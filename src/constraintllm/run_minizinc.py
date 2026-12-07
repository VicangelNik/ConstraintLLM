"""MiniZinc generation (first step): ask the LLM for a model and save it, without solving."""
from __future__ import annotations

from pathlib import Path

from tqdm import tqdm

from .config import MINIZINC_DATA_ROOT, MINIZINC_SYSTEM_MESSAGES, get_settings
from .data_loader import load_induscp_records
from .llm import get_llm
from .run_code import get_isolated_tmp_dir
from .run_csp import _slice_records, clip_text, generate_code
from .utils import extract_minizinc_code

CODE_FILE_NAME = "user_code.mzn"


def run_minizinc_generation(method: str, max_items: int = 0, problem: str = "") -> list[Path]:
    """Generate a MiniZinc model per selected problem and save it as tmp/<problem>_*/user_code.mzn."""
    settings = get_settings()
    print(f"[minizinc] method={method}")
    llm = get_llm(settings)
    records = _slice_records(load_induscp_records(data_root=MINIZINC_DATA_ROOT), max_items, problem)
    saved: list[Path] = []
    for record in tqdm(records, total=len(records)):
        # No retrieved examples for any method yet: the knowledge base holds PyCSP3 code only.
        prompt = "The problem:\n" + clip_text(record.problem, settings.prompt_problem_max_chars)
        code = generate_code(llm, MINIZINC_SYSTEM_MESSAGES[method], prompt,
                             extractor=extract_minizinc_code)
        if not code:
            print(f"[minizinc] problem={record.name} status=skipped reason=code_generation_failed")
            continue
        path = get_isolated_tmp_dir(record.name) / CODE_FILE_NAME
        path.write_text(code + "\n", encoding="utf-8")
        saved.append(path)
        print(f"[minizinc] problem={record.name} status=saved path={path}")
    print(f"[minizinc] saved={len(saved)} skipped={len(records) - len(saved)}")
    return saved
