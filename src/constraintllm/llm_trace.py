"""Record every LLM request (input and output) to disk for later inspection.

Output layout (one directory per run):
    outputs/llm_calls/<run_tag>/calls_<pid>.jsonl   one JSON object per LLM request attempt
    outputs/llm_calls/<run_tag>/<problem>.md        readable transcript, one section per call

Each record is flushed immediately, so data survives a crash or a killed run.
Set CONSTRAINTLLM_TRACE_LLM=0 to disable.
"""
from __future__ import annotations

import datetime
import json
import os
import threading
from contextvars import ContextVar

from .config import OUTPUT_ROOT
from .utils import ensure_dir, sanitize_name

_context: ContextVar[dict] = ContextVar("llm_trace_context", default={})
_lock = threading.Lock()
_counter = 0
_run_tag: str | None = None


def is_enabled() -> bool:
    """Return whether tracing is turned on (default on)."""
    return os.environ.get("CONSTRAINTLLM_TRACE_LLM", "1").strip().lower() not in {"0", "false", "no", "off"}


def get_run_tag() -> str:
    """Return the run tag shared by the parent and its shard children."""
    global _run_tag
    if _run_tag is None:
        _run_tag = os.environ.get("CONSTRAINTLLM_RUN_TAG", "").strip() or datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    return _run_tag


def get_trace_dir():
    """Return the directory for this run's traces."""
    return OUTPUT_ROOT / "llm_calls" / get_run_tag()


def set_context(**fields) -> None:
    """Merge fields (problem, method, case, round, ...) into the context attached to later calls."""
    merged = dict(_context.get())
    merged.update({key: value for key, value in fields.items() if value is not None})
    _context.set(merged)


def clear_context(*keys: str) -> None:
    """Remove the given keys from the context."""
    merged = {key: value for key, value in _context.get().items() if key not in keys}
    _context.set(merged)


def record_call(*, purpose: str, model: str, temperature: float, system_prompt: str, prompt: str,
                response: str | None, error: str | None, attempt: int, elapsed_sec: float,
                finish_reason: str | None = None, usage: dict | None = None) -> None:
    """Append one request attempt to the JSONL file and the per-problem transcript."""
    if not is_enabled():
        return
    global _counter
    context = dict(_context.get())
    with _lock:
        _counter += 1
        call_id = _counter
    record = {
        "call_id": f"{os.getpid()}-{call_id}",
        "timestamp": datetime.datetime.now().isoformat(timespec="milliseconds"),
        **context,
        "purpose": purpose,
        "model": model,
        "temperature": temperature,
        "attempt": attempt,
        "elapsed_sec": round(elapsed_sec, 3),
        "finish_reason": finish_reason,
        "usage": usage,
        "error": error,
        "system_prompt": system_prompt,
        "prompt": prompt,
        "prompt_chars": len(prompt),
        "response": response,
        "response_chars": len(response) if response else 0,
    }
    try:
        trace_dir = get_trace_dir()
        ensure_dir(trace_dir)
        with _lock:
            with (trace_dir / f"calls_{os.getpid()}.jsonl").open("a", encoding="utf-8") as fp:
                fp.write(json.dumps(record, ensure_ascii=False) + "\n")
            problem = sanitize_name(str(context.get("problem", "_no_problem")))
            with (trace_dir / f"{problem}_{os.getpid()}.md").open("a", encoding="utf-8") as fp:
                fp.write(_format_markdown(record))
    except Exception as exc:  # tracing must never break an experiment
        print(f"[trace] failed to write LLM trace: {type(exc).__name__}: {exc}")


def _format_markdown(record: dict) -> str:
    meta = ", ".join(f"{key}={record[key]}" for key in ("problem", "method", "case", "round", "temperature", "attempt", "elapsed_sec", "finish_reason") if record.get(key) is not None)
    usage = f"\nusage: {record['usage']}" if record.get("usage") else ""
    error = f"\n\n**ERROR:** {record['error']}" if record.get("error") else ""
    return (
        f"\n\n---\n## [{record['call_id']}] {record['purpose']}  ({record['timestamp']})\n"
        f"{meta}{usage}\n\n"
        f"### System prompt\n````text\n{record['system_prompt']}\n````\n\n"
        f"### User prompt ({record['prompt_chars']} chars)\n````text\n{record['prompt']}\n````\n\n"
        f"### Response ({record['response_chars']} chars)\n````text\n{record['response'] or ''}\n````{error}\n"
    )
