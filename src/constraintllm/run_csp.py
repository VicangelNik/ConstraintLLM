from __future__ import annotations

import argparse
import datetime
import difflib
import os
import subprocess
import sys
import time
from dataclasses import replace
from pathlib import Path
from tqdm import tqdm

from .classify_tag import classify_tag
from .config import CARM_WITH_CONSTRAINTS_SYSTEM_MESSAGE, COT_SYSTEM_MESSAGE, OUTPUT_ROOT, SYSTEM_MESSAGE_DIRECT, \
    TOT_THOUGHT_SYSTEM_MESSAGE, get_settings
from .data_loader import load_induscp_records, load_retrieval_corpus
from .embedding_retrieval import EmbeddingRetriever
from .llm import get_llm
from .profiler_tool import profiler
from .reranker import rerank_documents
from .run_code import evaluate_generated_code
from .tag_based_retrieval import tag_based_retrieval
from .utils import dump_json, ensure_dir, extract_python_code, sanitize_name


def _get_int_env(name: str, default_value: int) -> int:
    """Read an integer environment variable."""
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default_value
    try:
        return int(raw)
    except ValueError:
        return default_value


def _get_shard_indices(workers: int) -> list[int]:
    """Read shard indices to execute, defaulting to all shards."""
    raw = os.environ.get("CONSTRAINTLLM_SHARD_FILTER", "").strip()
    if not raw:
        return list(range(workers))
    shard_indices: list[int] = []
    for part in raw.split(","):
        token = part.strip()
        if not token:
            continue
        try:
            value = int(token)
        except ValueError:
            raise ValueError(f"Invalid CONSTRAINTLLM_SHARD_FILTER token: {token}") from None
        normalized = value - 1 if value >= 1 else value
        if normalized < 0 or normalized >= workers:
            raise ValueError(f"Shard filter out of range: {value} for workers={workers}")
        if normalized not in shard_indices:
            shard_indices.append(normalized)
    if not shard_indices:
        raise ValueError("CONSTRAINTLLM_SHARD_FILTER is empty after parsing")
    return shard_indices


def _parse_problem_filter(problem: str) -> list[str]:
    """Split a comma-separated problem filter into unique, ordered names."""
    names: list[str] = []
    for part in problem.split(","):
        name = part.strip()
        if name and name not in names:
            names.append(name)
    return names


def _validate_problem_filter(wanted: list[str], records: list) -> list[str]:
    """Resolve requested names (case-insensitive) to exact record names or raise with suggestions."""
    by_lower = {record.name.lower(): record.name for record in records}
    resolved: list[str] = []
    errors: list[str] = []
    for name in wanted:
        exact = by_lower.get(name.lower())
        if exact is None:
            close = difflib.get_close_matches(name, [r.name for r in records], n=3, cutoff=0.5)
            errors.append(f"{name}" + (f" (did you mean: {', '.join(close)}?)" if close else ""))
        elif exact not in resolved:
            resolved.append(exact)
    if errors:
        raise ValueError(f"Unknown problem(s) in --problem: {'; '.join(errors)}. Use --list-problems to see names.")
    return resolved


def _slice_records(records: list, max_items: int, problem: str = "") -> list:
    """Filter by problem name, limit to the first N, then apply the shard split."""
    wanted = _parse_problem_filter(problem)
    if wanted:
        allowed = set(_validate_problem_filter(wanted, records))
        records = [record for record in records if record.name in allowed]
    sliced = records[:max_items] if max_items > 0 else list(records)
    shard_total = _get_int_env("CONSTRAINTLLM_SHARD_TOTAL", 1)
    shard_index = _get_int_env("CONSTRAINTLLM_SHARD_INDEX", 0)
    if shard_total <= 1:
        return sliced
    if shard_index < 0 or shard_index >= shard_total:
        raise ValueError(f"Invalid shard index: {shard_index}/{shard_total}")
    return [record for idx, record in enumerate(sliced) if idx % shard_total == shard_index]


def clip_text(text: str, max_chars: int) -> str:
    """Hard-truncate text by character count."""
    if max_chars <= 0:
        return ""
    if len(text) <= max_chars:
        return text
    return text[:max_chars] + "\n...[truncated]..."


def build_reference_prefix(examples: list[dict], settings, model_label: str = "PyCSP3",
                           code_fence: str = "python") -> tuple[str, list[dict]]:
    """Build a context prefix from retrieved examples and return it with the examples that fit."""
    if not examples:
        return "", []
    lines = [f"Here are some reference problems and {model_label} models:"]
    current_length = len(lines[0])
    included: list[dict] = []
    for index, item in enumerate(examples, start=1):
        example_problem = clip_text(item.get("problem", "").strip(), settings.retrieval_example_problem_max_chars)
        example_code = clip_text(item.get("code", "").strip(), settings.retrieval_example_code_max_chars)
        problem_block = f"Example {index} Problem:\n{example_problem}"
        code_block = f"Example {index} Code:\n```{code_fence}\n{example_code}\n```"
        projected = current_length + len(problem_block) + len(code_block) + 4
        if projected > settings.retrieval_total_max_chars:
            break
        lines.append(problem_block)
        lines.append(code_block)
        included.append(item)
        current_length = projected
    return "\n\n".join(lines) + "\n\n", included


def build_carm_reference_prefix(examples: list[dict], settings, code_fence: str = "python") -> tuple[str, list[dict]]:
    """Build the original TAG-style reference prefix and return it with the examples that fit."""
    if not examples:
        return "", []
    lines = ["Here are some similar questions and codes for reference:"]
    current_length = len(lines[0])
    included: list[dict] = []
    for index, item in enumerate(examples, start=1):
        example_problem = clip_text(item.get("problem", "").strip(), settings.retrieval_example_problem_max_chars)
        example_code = clip_text(item.get("code", "").strip(), settings.retrieval_example_code_max_chars)
        problem_block = f"description{index}: {example_problem}"
        code_block = f"result code{index}:\n```{code_fence}\n{example_code}\n```"
        projected = current_length + len(problem_block) + len(code_block) + 4
        if projected > settings.retrieval_total_max_chars:
            break
        lines.append(problem_block)
        lines.append(code_block)
        included.append(item)
        current_length = projected
    return "\n\n".join(lines) + "\n\n", included


def _carm_rerank_examples(problem_text: str, examples: list[dict], settings) -> list[dict]:
    """Optionally rerank TAG-retrieved examples with an external reranker."""
    endpoint = os.environ.get("CONSTRAINTLLM_RERANK_ENDPOINT", "").strip()
    if not endpoint or not examples:
        return examples
    documents = [item.get("problem", "") for item in examples]
    reranked_documents = rerank_documents(problem_text, documents, endpoint=endpoint, topk=settings.topk)
    ranked_examples: list[dict] = []
    for document in reranked_documents:
        for item in examples:
            if item.get("problem", "") == document and item not in ranked_examples:
                ranked_examples.append(item)
                break
    return ranked_examples or examples[: settings.topk]


def prepare_examples(method: str, problem_text: str, record, retrieval_corpus: list[dict], llm, settings,
                     embedding_retriever: EmbeddingRetriever | None = None) -> tuple[list[dict], list[str]]:
    """Prepare retrieved examples and tags for the selected method."""
    # Never show the model the knowledge-base entry of the problem being solved.
    retrieval_corpus = [item for item in retrieval_corpus if item.get("name") != record.name]
    if method == "RAG":
        if embedding_retriever is None:
            raise ValueError("RAG requires an embedding retriever")
        candidates = embedding_retriever.topk(problem_text, settings.topk + 1)
        return [item for item in candidates if item.get("name") != record.name][: settings.topk], []
    if method in {"CARM", "TOT"}:
        tags = classify_tag(problem_text, preset_constraints=record.constraints, llm=llm)
        tag_topk = settings.topk * 2 if os.environ.get("CONSTRAINTLLM_RERANK_ENDPOINT", "").strip() else settings.topk
        examples = tag_based_retrieval(tags, retrieval_corpus, tag_topk)
        examples = _carm_rerank_examples(problem_text, examples, settings)
        return list(reversed(examples[: settings.topk])), tags
    return [], []


def build_method_prompt(method: str, problem_text: str, record, retrieval_corpus: list[dict], llm, settings,
                        embedding_retriever: EmbeddingRetriever | None = None, model_label: str = "PyCSP3",
                        code_fence: str = "python") -> tuple[str, list[str], list[dict], list[dict]]:
    """Build the input prompt for the selected method."""
    examples, tags = prepare_examples(method, problem_text, record, retrieval_corpus, llm, settings,
                                      embedding_retriever=embedding_retriever)
    if method == "CARM":
        prefix, used = build_carm_reference_prefix(examples, settings, code_fence=code_fence)
        prompt = prefix + "The problem:\n" + problem_text if examples else "The problem:\n" + problem_text
    else:
        prefix, used = build_reference_prefix(examples, settings, model_label=model_label, code_fence=code_fence)
        prompt = prefix + problem_text if examples else problem_text
    dropped = [item for item in examples if item not in used]
    return prompt, tags, used, dropped


def generate_code(llm, system_prompt: str, prompt: str, extractor=extract_python_code) -> str | None:
    """Generate code and retry once at low temperature if needed."""
    try:
        print("[generate] calling LLM")
        response = llm(system_prompt, prompt, temperature=0.01)
        code = extractor(response)
        if code:
            return code
        print(f"[generate] no code extracted, retrying; response start: {response[:300]!r}")
        retry_response = llm(system_prompt, prompt, temperature=0.0)
        return extractor(retry_response)
    except Exception as exc:
        print(f"[generate] failed: {type(exc).__name__}: {exc}")
        # Return no code on generation timeout or API errors so the caller can skip the item.
        return None


def generate_code_for_method(method: str, llm, prompt: str) -> str | None:
    """Generate code with the method-specific fallback strategy."""
    system_prompt = COT_SYSTEM_MESSAGE if method == "COT" else SYSTEM_MESSAGE_DIRECT
    code = generate_code(llm, system_prompt, prompt)
    if code or method != "CARM":
        return code
    return generate_code(llm, CARM_WITH_CONSTRAINTS_SYSTEM_MESSAGE, prompt)


def generate_thought(llm, prompt: str, temperature: float) -> str:
    """Generate a short modelling plan."""
    return llm(TOT_THOUGHT_SYSTEM_MESSAGE, prompt, temperature=temperature).strip()


def evaluate_candidate_quick(record, code: str, problem_text: str, llm, settings) -> int:
    """Quickly score candidate code on one case to reduce TOT selection cost."""
    quick_settings = replace(settings, cases_per_problem=1, revision_times=0)
    result = evaluate_generated_code(record, code, problem_text, llm=llm, settings=quick_settings)
    return int(result["score"])


def generate_code_with_tot(record, problem_text: str, base_prompt: str, llm, settings) -> str | None:
    """Generate candidates with a lightweight TOT flow and pick the best one."""
    initial_thoughts = max(1, _get_int_env("CONSTRAINTLLM_TOT_INITIAL_THOUGHTS", 2))
    max_depth = max(1, _get_int_env("CONSTRAINTLLM_TOT_MAX_DEPTH", 2))
    branches_per_level = max(1, _get_int_env("CONSTRAINTLLM_TOT_BRANCHES_PER_LEVEL", 2))

    thought_nodes: list[dict] = []
    best_code: str | None = None
    best_score = -1

    for index in range(initial_thoughts):
        thought_prompt = (
            f"{base_prompt}\n\n"
            f"Draft plan {index + 1}:\n"
            "Summarize a modelling approach for this problem."
        )
        try:
            content = generate_thought(llm, thought_prompt, temperature=0.7)
        except Exception:
            continue
        if not content:
            continue
        thought_nodes.append(
            {
                "content": content,
                "score": None,
                "level": 0,
                "parent_idx": None,
                "idx": len(thought_nodes),
            }
        )

    if not thought_nodes:
        return generate_code(llm, SYSTEM_MESSAGE_DIRECT, base_prompt)

    for current_level in range(max_depth):
        current_nodes = [node for node in thought_nodes if node["level"] == current_level]
        for node in current_nodes:
            code_prompt = (
                f"{base_prompt}\n\n"
                "Use the following modelling plan as guidance:\n"
                f"{node['content']}\n\n"
                "Now write the final PyCSP3 code."
            )
            code = generate_code(llm, SYSTEM_MESSAGE_DIRECT, code_prompt)
            if not code:
                node["score"] = -1
                continue
            score = evaluate_candidate_quick(record, code, problem_text, llm, settings)
            node["score"] = score
            if score > best_score:
                best_score = score
                best_code = code

        if current_level >= max_depth - 1:
            break

        ranked_nodes = sorted(
            current_nodes,
            key=lambda item: item["score"] if item["score"] is not None else -1,
            reverse=True,
        )
        parents = [item for item in ranked_nodes[:branches_per_level] if (item["score"] or 0) >= 0]
        for parent in parents:
            refine_prompt = (
                f"{base_prompt}\n\n"
                "Previous modelling plan:\n"
                f"{parent['content']}\n\n"
                "Refine this plan. Focus on missing constraints, objective modelling, and variable definitions."
            )
            try:
                refined = generate_thought(llm, refine_prompt, temperature=0.5)
            except Exception:
                continue
            if not refined:
                continue
            thought_nodes.append(
                {
                    "content": refined,
                    "score": None,
                    "level": current_level + 1,
                    "parent_idx": parent["idx"],
                    "idx": len(thought_nodes),
                }
            )

    if best_code:
        return best_code
    return generate_code(llm, SYSTEM_MESSAGE_DIRECT, base_prompt)


@profiler
def run_experiment(method: str, max_items: int = 0, problem: str = "") -> tuple[dict, list[dict]]:
    """Run one experiment pass."""
    experiment_start = time.perf_counter()
    settings = get_settings()
    llm = get_llm(settings)
    records = load_induscp_records()
    records = _slice_records(records, max_items, problem)

    retrieval_corpus = []
    embedding_retriever: EmbeddingRetriever | None = None
    if method in {"RAG", "CARM", "TOT"}:
        if not settings.retrieval_corpus:
            raise ValueError(f"{method} requires CONSTRAINTLLM_RETRIEVAL_CORPUS")
        retrieval_corpus = load_retrieval_corpus(settings.retrieval_corpus)
    if method == "RAG":
        if not settings.embedding_model:
            raise ValueError("RAG requires CONSTRAINTLLM_EMBEDDING_MODEL")
        embedding_retriever = EmbeddingRetriever(settings)
        embedding_retriever.build_index(retrieval_corpus)

    total_score = 0
    total_fix_success = 0
    all_details: list[dict] = []
    processed = 0
    skipped = 0

    for record in tqdm(records, total=len(records)):
        record_start = time.perf_counter()
        retrieved_examples: list[str] = []
        dropped_examples: list[str] = []
        try:
            problem_text = clip_text(record.problem, settings.prompt_problem_max_chars)
            retrieval_start = time.perf_counter()
            prompt, tags, examples, dropped = build_method_prompt(method, problem_text, record, retrieval_corpus, llm,
                                                                  settings, embedding_retriever=embedding_retriever)
            retrieval_elapsed = time.perf_counter() - retrieval_start
            retrieved_examples = [item.get("name", "") for item in examples]
            dropped_examples = [item.get("name", "") for item in dropped]
            print(
                f"[record] problem={record.name} stage=retrieval method={method} "
                f"elapsed={retrieval_elapsed:.2f}s tags={len(tags)} examples={len(examples)} dropped={len(dropped)}"
            )

            generation_start = time.perf_counter()
            if method == "TOT":
                code = generate_code_with_tot(record, problem_text, prompt, llm, settings)
            else:
                code = generate_code_for_method(method, llm, prompt)
            generation_elapsed = time.perf_counter() - generation_start
            print(
                f"[record] problem={record.name} stage=generation method={method} "
                f"elapsed={generation_elapsed:.2f}s code_ok={bool(code)}"
            )
            if not code:
                skipped += 1
                total_elapsed = time.perf_counter() - record_start
                print(
                    f"[record] problem={record.name} stage=done status=skipped "
                    f"elapsed={total_elapsed:.2f}s reason=code_generation_failed_or_timed_out"
                )
                all_details.append(
                    {
                        "file_path": record.name,
                        "input": None,
                        "score": 0,
                        "expected_output": None,
                        "predicted_output": None,
                        "stdout": "",
                        "stderr": "record_error: code_generation_failed_or_timed_out",
                        "code": "",
                        "record_elapsed_sec": round(total_elapsed, 3),
                        "retrieval_elapsed_sec": round(retrieval_elapsed, 3),
                        "generation_elapsed_sec": round(generation_elapsed, 3),
                        "retrieved_examples": retrieved_examples,
                        "dropped_examples": dropped_examples,
                    }
                )
                continue

            evaluation_start = time.perf_counter()
            result = evaluate_generated_code(record, code, problem_text, llm=llm, settings=settings)
            evaluation_elapsed = time.perf_counter() - evaluation_start
            total_score += result["score"]
            total_fix_success += result["fix_success"]
            for case_detail in result["details"]:
                case_detail["retrieved_examples"] = retrieved_examples
                case_detail["dropped_examples"] = dropped_examples
            all_details.extend(result["details"])
            processed += 1
            total_elapsed = time.perf_counter() - record_start
            print(
                f"[record] problem={record.name} stage=done status=processed score={result['score']} "
                f"fix_success={result['fix_success']} retrieval={retrieval_elapsed:.2f}s "
                f"generation={generation_elapsed:.2f}s evaluation={evaluation_elapsed:.2f}s "
                f"total={total_elapsed:.2f}s"
            )
        except Exception as exc:
            # Skip a failed problem so the current shard can continue running.
            skipped += 1
            total_elapsed = time.perf_counter() - record_start
            print(
                f"[record] problem={record.name} stage=done status=exception "
                f"elapsed={total_elapsed:.2f}s error={type(exc).__name__}"
            )
            all_details.append(
                {
                    "file_path": record.name,
                    "input": None,
                    "score": 0,
                    "expected_output": None,
                    "predicted_output": None,
                    "stdout": "",
                    "stderr": f"record_error: {exc}",
                    "code": "",
                    "record_elapsed_sec": round(total_elapsed, 3),
                    "retrieved_examples": retrieved_examples,
                    "dropped_examples": dropped_examples,
                }
            )
            continue

    experiment_elapsed = time.perf_counter() - experiment_start
    summary = {
        "dataset": "IndusCP",
        "method": method,
        "model": settings.model_name,
        "api_base": settings.api_base,
        "time_limit": settings.time_limit,
        "topk": settings.topk,
        "revision_times": settings.revision_times,
        "cases_per_problem": settings.cases_per_problem,
        "max_items": max_items,
        "problem_filter": _parse_problem_filter(problem),
        "shard_total": _get_int_env("CONSTRAINTLLM_SHARD_TOTAL", 1),
        "shard_index": _get_int_env("CONSTRAINTLLM_SHARD_INDEX", 0),
        "processed_problems": processed,
        "skipped_problems": skipped,
        "total_score": total_score,
        "total_fix_success": total_fix_success,
        "experiment_elapsed_sec": round(experiment_elapsed, 3),
    }
    print(
        f"[experiment] method={method} processed={processed} skipped={skipped} "
        f"score={total_score} fix_success={total_fix_success} elapsed={experiment_elapsed:.2f}s"
    )
    return summary, all_details


def _get_parallel_workers() -> int:
    """Read the shard parallelism configured for the parent process."""
    return max(1, _get_int_env("CONSTRAINTLLM_PARALLEL_WORKERS", 1))


def _run_parallel_by_shard_if_needed(method: str, max_items: int, problem: str = "", minizinc: bool = False) -> bool:
    """Spawn child shard processes from the parent process when needed."""
    workers = _get_parallel_workers()
    if workers <= 1:
        return False
    if os.environ.get("CONSTRAINTLLM_SHARD_TOTAL", "").strip():
        return False

    log_dir = OUTPUT_ROOT.parent / "logs"
    ensure_dir(log_dir)
    run_tag = datetime.datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    children: list[tuple[int, subprocess.Popen, Path, object]] = []
    package_root = OUTPUT_ROOT.parent
    src_dir = package_root / "src"
    shard_indices = _get_shard_indices(workers)

    try:
        for shard_index in shard_indices:
            env = os.environ.copy()
            env["CONSTRAINTLLM_PARALLEL_WORKERS"] = "1"
            env["CONSTRAINTLLM_SHARD_TOTAL"] = str(workers)
            env["CONSTRAINTLLM_SHARD_INDEX"] = str(shard_index)
            current_pythonpath = env.get("PYTHONPATH", "").strip()
            env["PYTHONPATH"] = f"{src_dir}:{current_pythonpath}" if current_pythonpath else str(src_dir)
            log_path = log_dir / f"{sanitize_name(method.lower())}_shard{shard_index + 1}of{workers}_{run_tag}.log"
            log_fp = log_path.open("w", encoding="utf-8")
            cmd = [
                sys.executable,
                "-m",
                "constraintllm.run_csp",
                "--method",
                method,
                "--max-items",
                str(max_items),
            ]
            if problem:
                cmd += ["--problem", problem]
            if minizinc:
                cmd.append("--minizinc")
            proc = subprocess.Popen(
                cmd,
                cwd=package_root,
                env=env,
                stdout=log_fp,
                stderr=subprocess.STDOUT,
                text=True,
            )
            children.append((shard_index, proc, log_path, log_fp))
            print(f"[parallel] shard {shard_index + 1}/{workers} started pid={proc.pid} log={log_path}")

        failed = []
        for shard_index, proc, log_path, log_fp in children:
            rc = proc.wait()
            log_fp.close()
            if rc != 0:
                failed.append((shard_index + 1, rc, str(log_path)))
                print(f"[parallel] shard {shard_index + 1}/{workers} failed rc={rc} log={log_path}")
            else:
                print(f"[parallel] shard {shard_index + 1}/{workers} finished log={log_path}")

        if failed:
            raise RuntimeError(f"parallel shards failed: {failed}")
        print("[parallel] all shards finished")
        return True
    finally:
        for _, proc, _, log_fp in children:
            if proc.poll() is None:
                try:
                    proc.terminate()
                except Exception:
                    pass
            if not log_fp.closed:
                try:
                    log_fp.close()
                except Exception:
                    pass


def save_experiment_outputs(summary: dict, details: list[dict]) -> tuple[Path, Path]:
    """Save experiment outputs."""
    ensure_dir(OUTPUT_ROOT)
    timestamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    method = sanitize_name(summary["method"])
    model = sanitize_name(summary["model"])
    summary_path = OUTPUT_ROOT / f"induscp_{timestamp}_{method}_{model}_summary.json"
    details_path = OUTPUT_ROOT / f"induscp_{timestamp}_{method}_{model}_details.json"
    dump_json(summary, summary_path)
    dump_json(details, details_path)
    return summary_path, details_path


def build_parser() -> argparse.ArgumentParser:
    """Build the command-line parser."""
    parser = argparse.ArgumentParser(description="Run constraintllm CSP experiments on IndusCP.")
    parser.add_argument("--method", choices=["DIRECT", "COT", "RAG", "CARM", "TOT"], default="COT")
    parser.add_argument("--max-items", type=int, default=0, help="Only run the first N problems.")
    parser.add_argument("--problem", default="",
                        help="Comma-separated problem names to run (case-insensitive). Applied before --max-items.")
    parser.add_argument("--minizinc", action="store_true",
                        help="Generate MiniZinc models instead of PyCSP3 code, run them with MiniZinc and Gecode and score them "
                             "(any method; RAG/CARM/TOT retrieve MiniZinc examples from data_minizinc/knowledge_base.json; "
                             "no repair yet; problems from data_minizinc/).")
    parser.add_argument("--list-problems", action="store_true", help="Print available problem names and exit.")
    return parser


def main() -> None:
    """Run the command-line entry point."""
    parser = build_parser()
    args = parser.parse_args()
    records = load_induscp_records()
    if args.list_problems:
        print("\n".join(record.name for record in records))
        return
    try:
        # Validate once in the parent so a typo fails fast instead of in every shard.
        _validate_problem_filter(_parse_problem_filter(args.problem), records)
    except ValueError as exc:
        parser.error(str(exc))
    if _run_parallel_by_shard_if_needed(args.method, args.max_items, args.problem, args.minizinc):
        return
    if args.minizinc:
        from .run_minizinc import run_minizinc_experiment, save_minizinc_outputs

        summary, details = run_minizinc_experiment(args.method, max_items=args.max_items, problem=args.problem)
        summary_path, details_path = save_minizinc_outputs(summary, details)
        print(f"Summary saved to: {summary_path}")
        print(f"Details saved to: {details_path}")
        print(f"Total score: {summary['total_score']}/{summary['total_cases']}")
        return
    summary, details = run_experiment(args.method, max_items=args.max_items, problem=args.problem)
    summary_path, details_path = save_experiment_outputs(summary, details)
    print(f"Summary saved to: {summary_path}")
    print(f"Details saved to: {details_path}")
    print(f"Total score: {summary['total_score']}")


if __name__ == "__main__":
    main()
