"""MiniZinc backend: ask the LLM for a model, run it with MiniZinc (Gecode by default) and score it like PyCSP3."""
from __future__ import annotations

import datetime
import os
import re
import shutil
import subprocess
import time
from pathlib import Path
from tqdm import tqdm

from .config import MINIZINC_DATA_ROOT, MINIZINC_RETRIEVAL_CORPUS, MINIZINC_SYSTEM_MESSAGES, OUTPUT_ROOT, get_settings
from .data_loader import load_induscp_records, load_retrieval_corpus
from .embedding_retrieval import EmbeddingRetriever
from .llm import get_llm
from .run_code import extract_cost, get_isolated_tmp_dir, terminate_process_group
from .run_csp import _get_int_env, _parse_problem_filter, _slice_records, build_method_prompt, clip_text, generate_code
from .utils import collect_case_pairs, dump_json, ensure_dir, extract_minizinc_code, sanitize_name

CODE_FILE_NAME = "user_code.mzn"
DATA_PATTERNS = ("*.dzn", "*.json")  # MiniZinc instance data: .dzn (allows % comments) or plain .json
SOLVER = "gecode"
MACOS_APP_BIN = "/Applications/MiniZincIDE.app/Contents/Resources/minizinc"
# Extra seconds after MiniZinc's own --time-limit so it can print its best solution before Python kills it.
TIMEOUT_GRACE_SEC = 10

RETRIEVAL_METHODS = {"RAG", "CARM", "TOT"}


def load_minizinc_corpus() -> list[dict]:
    """Knowledge-base entries whose code is MiniZinc (the rest of the file still holds PyCSP3 code)."""
    corpus = load_retrieval_corpus(MINIZINC_RETRIEVAL_CORPUS)
    return [item for item in corpus if item.get("code") and "pycsp3" not in item["code"].lower()]


def get_minizinc_bin() -> str:
    """Return the MiniZinc executable: env var, then PATH, then the macOS IDE bundle."""
    configured = os.environ.get("CONSTRAINTLLM_MINIZINC_BIN", "").strip()
    if configured:
        return configured
    found = shutil.which("minizinc")
    if found:
        return found
    if Path(MACOS_APP_BIN).exists():
        return MACOS_APP_BIN
    raise FileNotFoundError("MiniZinc not found: install it or set CONSTRAINTLLM_MINIZINC_BIN")


def run_minizinc_model(code_path: Path, data_path: Path, time_limit: int) -> tuple[str, str]:
    """Run one model on one data file and return stdout and stderr."""
    command = [get_minizinc_bin(), "--solver", SOLVER, "--output-objective",
               "--time-limit", str(time_limit * 1000), str(code_path), str(data_path)]
    start = time.perf_counter()
    process = None
    try:
        process = subprocess.Popen(command, cwd=code_path.parent, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                   text=True, start_new_session=True)
        stdout, stderr = process.communicate(timeout=time_limit + TIMEOUT_GRACE_SEC)
        print(f"[solver] status=ok rc={process.returncode} elapsed={time.perf_counter() - start:.2f}s "
              f"cmd={' '.join(command)}")
        return stdout, stderr
    except subprocess.TimeoutExpired:
        print(f"[solver] status=timeout elapsed={time.perf_counter() - start:.2f}s cmd={' '.join(command)}")
        return "Timeout: solver exceeded the time limit", "Timeout"
    except Exception as exc:
        print(f"[solver] status=error error={type(exc).__name__} cmd={' '.join(command)}")
        return f"Error: {exc}", str(exc)
    finally:
        if process is not None:
            terminate_process_group(process.pid)


def extract_minizinc_value(stdout: str) -> str | None:
    """Read the answer from the last solution MiniZinc printed (before its last '----------')."""
    if "----------" not in stdout:
        return None  # no solution: compile error, unsatisfiable, unknown or timeout
    last_solution = stdout.rsplit("----------", 1)[0].rsplit("----------", 1)[-1]
    value = extract_cost(last_solution)  # "my answer is <v>" for satisfaction problems
    if value is not None:
        return value
    match = re.search(r"_objective\s*=\s*(-?\d+)", last_solution)  # printed by --output-objective
    return match.group(1) if match else None


def evaluate_minizinc_code(record, code: str, settings) -> dict:
    """Run the model on every case of the problem and score exact matches with N.out (no repair yet)."""
    tmp_dir = get_isolated_tmp_dir(record.name)
    code_path = tmp_dir / CODE_FILE_NAME
    code_path.write_text(code + "\n", encoding="utf-8")
    details = []
    total_score = 0
    for input_path, output_path in collect_case_pairs(record.base_dir, settings.cases_per_problem, DATA_PATTERNS):
        if output_path is None:
            print(f"[mzn-case] problem={record.name} input={input_path.name} skipped=no_expected_output")
            continue
        expected = output_path.read_text(encoding="utf-8").strip()
        case_start = time.perf_counter()
        stdout, stderr = run_minizinc_model(code_path, input_path, settings.time_limit)
        predicted = extract_minizinc_value(stdout)
        score = 1 if predicted == expected else 0
        total_score += score
        elapsed = time.perf_counter() - case_start
        print(f"[mzn-case] problem={record.name} input={input_path.name} score={score} "
              f"expected={expected} predicted={predicted} elapsed={elapsed:.2f}s")
        details.append({
            "file_path": record.name,
            "input": input_path.name,
            "score": score,
            "expected_output": expected,
            "predicted_output": predicted,
            "stdout": stdout,
            "stderr": stderr,
            "code": code,
            "code_path": str(code_path),
            "case_elapsed_sec": round(elapsed, 3),
            "used_fix": False,
        })
    return {"score": total_score, "details": details}


def run_minizinc_experiment(method: str, max_items: int = 0, problem: str = "") -> tuple[dict, list[dict]]:
    """Generate a MiniZinc model per problem, run it with the solver and score it."""
    settings = get_settings()
    print(f"[minizinc] method={method} solver={SOLVER} bin={get_minizinc_bin()}")
    llm = get_llm(settings)
    records = _slice_records(load_induscp_records(data_root=MINIZINC_DATA_ROOT), max_items, problem)
    retrieval_corpus: list[dict] = []
    embedding_retriever: EmbeddingRetriever | None = None
    if method in RETRIEVAL_METHODS:
        retrieval_corpus = load_minizinc_corpus()
        print(f"[minizinc] retrieval corpus: {len(retrieval_corpus)} MiniZinc entries from {MINIZINC_RETRIEVAL_CORPUS}")
    if method == "RAG":
        if not settings.embedding_model:
            raise ValueError("RAG requires CONSTRAINTLLM_EMBEDDING_MODEL")
        embedding_retriever = EmbeddingRetriever(settings)
        embedding_retriever.build_index(retrieval_corpus)
    all_details: list[dict] = []
    total_score = processed = skipped = 0
    start = time.perf_counter()
    for record in tqdm(records, total=len(records)):
        problem_text = clip_text(record.problem, settings.prompt_problem_max_chars)
        retrieved_examples: list[str] = []
        if method in RETRIEVAL_METHODS:
            # Same retrieval as PyCSP3 (the problem's own entry is excluded), with MiniZinc examples.
            prompt, tags, examples, dropped = build_method_prompt(
                method, problem_text, record, retrieval_corpus, llm, settings,
                embedding_retriever=embedding_retriever, model_label="MiniZinc", code_fence="minizinc")
            retrieved_examples = [item.get("name", "") for item in examples]
            print(f"[minizinc] problem={record.name} retrieved={retrieved_examples} tags={tags} dropped={len(dropped)}")
        else:
            prompt = "The problem:\n" + problem_text
        code = generate_code(llm, MINIZINC_SYSTEM_MESSAGES[method], prompt, extractor=extract_minizinc_code)
        if not code:
            skipped += 1
            print(f"[minizinc] problem={record.name} status=skipped reason=code_generation_failed")
            continue
        result = evaluate_minizinc_code(record, code, settings)
        for case_detail in result["details"]:
            case_detail["retrieved_examples"] = retrieved_examples
        processed += 1
        total_score += result["score"]
        all_details.extend(result["details"])
    elapsed = time.perf_counter() - start
    summary = {
        "dataset": "IndusCP",
        "backend": "minizinc",
        "solver": SOLVER,
        "method": method,
        "model": settings.model_name,
        "api_base": settings.api_base,
        "time_limit": settings.time_limit,
        "topk": settings.topk if method in RETRIEVAL_METHODS else 0,
        "revision_times": 0,  # no repair loop yet
        "cases_per_problem": settings.cases_per_problem,
        "max_items": max_items,
        "problem_filter": _parse_problem_filter(problem),
        "shard_total": _get_int_env("CONSTRAINTLLM_SHARD_TOTAL", 1),
        "shard_index": _get_int_env("CONSTRAINTLLM_SHARD_INDEX", 0),
        "processed_problems": processed,
        "skipped_problems": skipped,
        "total_cases": len(all_details),
        "total_score": total_score,
        "total_fix_success": 0,
        "experiment_elapsed_sec": round(elapsed, 3),
    }
    print(f"[minizinc] method={method} processed={processed} skipped={skipped} "
          f"score={total_score}/{len(all_details)} elapsed={elapsed:.2f}s")
    return summary, all_details


def save_minizinc_outputs(summary: dict, details: list[dict]) -> tuple[Path, Path]:
    """Save outputs with the backend in the file name so they never mix with PyCSP3 runs."""
    ensure_dir(OUTPUT_ROOT)
    timestamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    stem = f"induscp_{timestamp}_{sanitize_name(summary['method'])}_minizinc_{sanitize_name(summary['model'])}"
    summary_path = OUTPUT_ROOT / f"{stem}_summary.json"
    details_path = OUTPUT_ROOT / f"{stem}_details.json"
    dump_json(summary, summary_path)
    dump_json(details, details_path)
    return summary_path, details_path
